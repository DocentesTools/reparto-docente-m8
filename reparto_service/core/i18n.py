"""Request-locale negotiation and HTTP-boundary message translation."""

from __future__ import annotations

import gettext
import re
from collections.abc import Mapping
from contextvars import ContextVar, Token
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from string import Formatter

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from reparto_service.core.errors import DomainHTTPException, JsonValue


DEFAULT_LOCALE = "en"
SUPPORTED_LOCALES = ("en", "es", "fr")
MAX_ACCEPT_LANGUAGE_BYTES = 1024
GETTEXT_DOMAIN = "reparto"
LOCALE_DIR = Path(__file__).resolve().parent.parent / "locales"

_LANGUAGE_RANGE_PATTERN = re.compile(r"^(?:\*|[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*)$")
_QUALITY_PATTERN = re.compile(r"^(?:0(?:\.\d{1,3})?|1(?:\.0{1,3})?)$")
_FIELD_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_FORMATTER = Formatter()
_current_locale: ContextVar[str] = ContextVar(
    "reparto_request_locale", default=DEFAULT_LOCALE
)

# These messages carry a count and therefore use the catalog's plural rules.
PLURAL_COUNT_PARAMS: Mapping[str, str] = {
    "hour_requirements.assigned_requirement_slot_s_would_change_resolve_them": (
        "generation_conflicts_count"
    ),
    "hour_requirements.expected_conflict_s_reconcile_but_plan_now_has": (
        "generation_conflicts_count"
    ),
    "planning_exchange.final_planning_export_is_blocked_by_blocking_validation": (
        "validations_blocking_count"
    ),
}


def _header_size(value: str) -> int:
    return len(value.encode("utf-8", errors="replace"))


def _parse_quality(parameter: str) -> float | None:
    """Return the ``q=`` weight of one parameter, or None when it is invalid."""
    name, separator, raw_quality = parameter.partition("=")
    if separator != "=" or name.strip().lower() != "q":
        return None
    raw_quality = raw_quality.strip()
    if not _QUALITY_PATTERN.fullmatch(raw_quality):
        return None
    return float(raw_quality)


def _parse_preference(position: int, item: str) -> tuple[str, float, int] | None:
    """Parse one ``Accept-Language`` item, or return None to skip it."""
    parts = [part.strip() for part in item.split(";")]
    language_range = parts[0] if parts else ""
    if not _LANGUAGE_RANGE_PATTERN.fullmatch(language_range):
        return None
    if len(parts) > 2:
        return None
    quality = _parse_quality(parts[1]) if len(parts) == 2 else 1.0
    if quality is None:
        return None
    return (language_range.lower(), quality, position)


def _locale_candidate(
    locale_position: int,
    locale: str,
    preferences: list[tuple[str, float, int]],
    wildcard: list[tuple[str, float, int]],
) -> tuple[float, int, int, str] | None:
    """Rank *locale* by its best matching preference, or None if refused."""
    explicit = [
        item
        for item in preferences
        if item[0] != "*" and item[0].split("-")[0] == locale
    ]
    matches = explicit or wildcard
    if not matches:
        return None
    best = min(matches, key=lambda item: (-item[1], item[2]))
    if best[1] > 0:
        return (-best[1], best[2], locale_position, locale)
    return None


def negotiate_locale(accept_language: str | None) -> str:
    """Select a supported locale from a bounded ``Accept-Language`` value."""
    if not accept_language or _header_size(accept_language) > MAX_ACCEPT_LANGUAGE_BYTES:
        return DEFAULT_LOCALE

    preferences: list[tuple[str, float, int]] = []
    for position, item in enumerate(accept_language.split(",")):
        preference = _parse_preference(position, item)
        if preference is not None:
            preferences.append(preference)

    wildcard = [item for item in preferences if item[0] == "*"]
    candidates: list[tuple[float, int, int, str]] = []
    for locale_position, locale in enumerate(SUPPORTED_LOCALES):
        candidate = _locale_candidate(locale_position, locale, preferences, wildcard)
        if candidate is not None:
            candidates.append(candidate)

    if not candidates:
        return DEFAULT_LOCALE
    return min(candidates)[3]


def current_locale() -> str:
    """Return the locale selected for the current request context."""
    return _current_locale.get()


def set_current_locale(locale: str) -> Token[str]:
    """Set a validated locale and return the token required for reset."""
    normalized = locale if locale in SUPPORTED_LOCALES else DEFAULT_LOCALE
    return _current_locale.set(normalized)


def reset_current_locale(token: Token[str]) -> None:
    """Restore the request-locale context represented by ``token``."""
    _current_locale.reset(token)


@lru_cache(maxsize=len(SUPPORTED_LOCALES))
def _bundled_catalog(locale: str) -> gettext.NullTranslations:
    return gettext.translation(
        GETTEXT_DOMAIN,
        localedir=LOCALE_DIR,
        languages=[locale],
        fallback=True,
    )


def _catalog(locale: str, localedir: Path | None = None) -> gettext.NullTranslations:
    if localedir is None:
        return _bundled_catalog(locale)
    return gettext.translation(
        GETTEXT_DOMAIN,
        localedir=localedir,
        languages=[locale],
        fallback=True,
    )


def _template_fields(template: str) -> frozenset[str] | None:
    fields: set[str] = set()
    try:
        parsed = _FORMATTER.parse(template)
        for _, field_name, format_spec, conversion in parsed:
            if field_name is None:
                continue
            if (
                _FIELD_PATTERN.fullmatch(field_name) is None
                or format_spec
                or conversion
            ):
                return None
            fields.add(field_name)
    except ValueError:
        return None
    return frozenset(fields)


def _formatted_or_default(
    template: str,
    default: str,
    params: Mapping[str, JsonValue],
) -> str:
    fields = _template_fields(template)
    if fields is None or fields != frozenset(params):
        return default
    try:
        return template.format_map(params)
    except (KeyError, ValueError, TypeError):
        return default


@dataclass(frozen=True)
class TranslationCatalog:
    """An explicit gettext translator and the revision its caller models.

    Request-bound messages may continue to use :func:`current_locale`, but a
    pure renderer receives this object as an input.  Formatting remains
    fail-safe: missing messages or a parameter-shape mismatch preserve the
    caller's supplied English compatibility fallback.
    """

    locale: str
    revision: str
    _translations: gettext.NullTranslations

    def gettext(
        self,
        code: str,
        default: str,
        params: Mapping[str, JsonValue],
    ) -> str:
        """Translate and format one message, or return ``default``."""
        template = self._translations.gettext(code)
        if template == code:
            return _formatted_or_default(default, default, params)
        return _formatted_or_default(template, default, params)

    def ngettext(
        self,
        code: str,
        plural_code: str,
        default: str,
        plural_default: str,
        count: int,
        params: Mapping[str, JsonValue],
    ) -> str:
        """Translate one plural using the loaded locale's plural rule."""
        template = self._translations.ngettext(code, plural_code, count)
        selected_default = default if count == 1 else plural_default
        if template in {code, plural_code}:
            return _formatted_or_default(selected_default, selected_default, params)
        return _formatted_or_default(template, selected_default, params)


def load_translation_catalog(
    locale: str,
    *,
    revision: str,
    localedir: Path | None = None,
) -> TranslationCatalog:
    """Load an explicit, revision-labelled translator for a pure consumer."""
    selected_locale = locale if locale in SUPPORTED_LOCALES else DEFAULT_LOCALE
    return TranslationCatalog(
        locale=selected_locale,
        revision=revision,
        _translations=_catalog(selected_locale, localedir),
    )


def translate_service_message(
    code: str,
    default: str,
    params: Mapping[str, JsonValue],
    *,
    locale: str | None = None,
    localedir: Path | None = None,
) -> str:
    """Translate one stable service-prose code, falling back without raising."""
    selected_locale = locale or current_locale()
    if selected_locale not in SUPPORTED_LOCALES or selected_locale == DEFAULT_LOCALE:
        return default

    catalog = _catalog(selected_locale, localedir)
    count_param = PLURAL_COUNT_PARAMS.get(code)
    if count_param is None:
        template = catalog.gettext(code)
    else:
        count = params.get(count_param)
        if not isinstance(count, int) or isinstance(count, bool):
            return default
        template = catalog.ngettext(code, f"{code}.plural", count)
    if template in {code, f"{code}.plural"}:
        return default
    return _formatted_or_default(template, default, params)


def translate_domain_message(
    code: str,
    default: str,
    params: Mapping[str, JsonValue],
    *,
    locale: str | None = None,
    localedir: Path | None = None,
) -> str:
    """Translate a domain-error code through the shared service catalog."""
    return translate_service_message(
        code,
        default,
        params,
        locale=locale,
        localedir=localedir,
    )


def translated_error_detail(error: DomainHTTPException) -> dict[str, JsonValue]:
    """Build the localized wire detail while preserving code and parameters."""
    return {
        "code": error.code,
        "message": translate_domain_message(
            error.code,
            error.message,
            error.params,
        ),
        "params": error.params,
    }


def localized_response_headers(
    headers: Mapping[str, str] | None = None,
    *,
    locale: str | None = None,
) -> dict[str, str]:
    """Return headers declaring that localized response prose varies by locale."""
    selected_locale = locale or current_locale()
    localized_headers = dict(headers or {})
    vary_key = next((key for key in localized_headers if key.lower() == "vary"), "Vary")
    vary_values = {
        value.strip().lower()
        for value in localized_headers.get(vary_key, "").split(",")
        if value.strip()
    }
    vary_values.add("accept-language")
    localized_headers[vary_key] = ", ".join(sorted(vary_values))
    localized_headers["Content-Language"] = selected_locale
    return localized_headers


async def domain_http_exception_handler(
    request: Request,
    error: DomainHTTPException,
) -> JSONResponse:
    """Translate service-owned exceptions at the HTTP boundary only."""
    del request
    locale = current_locale()
    return JSONResponse(
        status_code=error.status_code,
        content={"detail": translated_error_detail(error)},
        headers=localized_response_headers(error.headers, locale=locale),
    )


class LocaleMiddleware:
    """Bind the negotiated locale before dependencies and reset it reliably."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw_values = [
            value
            for name, value in scope.get("headers", [])
            if name.lower() == b"accept-language"
        ]
        header = b",".join(raw_values).decode("latin-1") if raw_values else None
        token = set_current_locale(negotiate_locale(header))
        try:
            await self.app(scope, receive, send)
        finally:
            reset_current_locale(token)


__all__ = [
    "DEFAULT_LOCALE",
    "GETTEXT_DOMAIN",
    "LOCALE_DIR",
    "MAX_ACCEPT_LANGUAGE_BYTES",
    "PLURAL_COUNT_PARAMS",
    "SUPPORTED_LOCALES",
    "LocaleMiddleware",
    "TranslationCatalog",
    "current_locale",
    "domain_http_exception_handler",
    "localized_response_headers",
    "load_translation_catalog",
    "negotiate_locale",
    "reset_current_locale",
    "set_current_locale",
    "translate_domain_message",
    "translate_service_message",
    "translated_error_detail",
]
