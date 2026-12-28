"""Fuentes de la sección Vídeo: direcciones, cabeceras y análisis.

Las funciones de análisis son puras (reciben el texto o el JSON ya descargado);
`VideoClient` hace las peticiones con el cliente protegido que le den.
"""

import json
import logging
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode, urlsplit

_LOGGER = logging.getLogger(__name__)

# ESPN los da como terminados (0-0), pero no se han jugado.
_NOT_PLAYED = frozenset({"STATUS_POSTPONED", "STATUS_CANCELED"})
_VIDEO_ID_RE = re.compile(r"^[\w-]{11}$")
_INITIAL_DATA_RE = re.compile(r"(?:var\s+)?ytInitialData\s*=\s*")
_PLAYABILITY_RE = re.compile(
    r'\\?"previewPlayabilityStatus\\?"\s*:\s*\{(?P<body>[^{}]*)\}',
    re.S,
)
_OK_STATUS_RE = re.compile(r'\\?"status\\?"\s*:\s*\\?"OK\\?"')
_PUBLISH_DATE_RE = re.compile(r'\\?"publishDate\\?"\s*:\s*\\?"([^"\\]+)\\?"')
_CLUB_SCORE_RE = re.compile(
    r"(?<!\d)(\d{1,2})\s*(?:-|–|—|:|vs\.?)\s*(\d{1,2})(?!\d)"
)
_CLUB_EXCLUDED_RE = re.compile(
    r"(?<!\w)(?:women's|women|femenino|femenina|femeni|frauen|youth|uyl|"
    r"juvenil|u19|inside|vlog|aftermovie|throwback|live|conferencia|"
    r"conferenza|training|reactions?|preview|previa)(?!\w)"
)
_CLUB_SUMMARY_RE = re.compile(
    r"(?<!\w)(?:resumen|highlights|recap|ozet|ozeti|zostrih|огляд|resume)"
    r"(?!\w)"
)
_CLUB_COMPETITION_RE = re.compile(
    r"(?<!\w)(?:champions|ucl|liga de campeones)(?!\w)"
)
_ESPN_HEADERS = {"User-Agent": "python-requests/2.31"}
_YOUTUBE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es",
    "Cookie": "SOCS=CAI",
}


class VideoSourceError(Exception):
    """Respuesta de una fuente que no se puede interpretar."""


@dataclass(frozen=True)
class MatchData:
    """Partido extraído del marcador de ESPN."""

    id: str
    season: str
    kickoff: str
    time_valid: bool
    state: str
    status: str
    home_id: str
    home_name: str
    home_logo: str | None
    away_id: str
    away_name: str
    away_logo: str | None
    home_score: int | None
    away_score: int | None
    goals: tuple[dict[str, Any], ...]
    stage: str = ""


@dataclass(frozen=True)
class Video:
    """Vídeo de YouTube con identificador válido."""

    id: str
    title: str


def normalize_name(text: object) -> str:
    """Sin tildes, en minúsculas, sin puntos y con espacios simples."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    plain = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    plain = plain.lower().replace(".", "")
    return re.sub(r"\s+", " ", plain).strip()


def _club_normalize(text: object) -> str:
    return normalize_name(text).replace("ø", "o").replace("ı", "i")


def _has_word(text: str, word: str) -> bool:
    if not word:
        return False
    return re.search(
        rf"(?<!\w){re.escape(word)}(?!\w)", text
    ) is not None


def _rival_present(text: str, rival_names: object) -> bool:
    for raw in rival_names or ():
        form = _club_normalize(raw)
        if not form:
            continue
        if _has_word(text, form):
            return True
        if len(form) >= 4 and any(
            form in token for token in re.findall(r"#(\w+)", text)
        ):
            return True
    return False


def club_title(
    title: str,
    rival_names: object,
    home_score: int,
    away_score: int,
) -> str | None:
    """Tipo de vídeo de club («summary», «score» o None) según su título."""
    if not isinstance(title, str):
        return None
    text = _club_normalize(title)
    if _CLUB_EXCLUDED_RE.search(text):
        return None
    if _has_word(text, "conference") and not re.search(
        r"(?<!\w)conference league(?!\w)", text
    ):
        return None
    if not _rival_present(text, rival_names):
        return None

    scores: list[tuple[int, int]] = []
    for first, second in _CLUB_SCORE_RE.findall(text):
        home = int(first)
        away = int(second)
        if home >= 20 and away == home + 1:
            continue
        scores.append((home, away))
    matches_score = any(
        pair in ((home_score, away_score), (away_score, home_score))
        for pair in scores
    )
    if scores and not matches_score:
        return None

    if _CLUB_SUMMARY_RE.search(text):
        return "summary"
    if matches_score and _CLUB_COMPETITION_RE.search(text):
        return "score"
    return None


def season_for(now: datetime, first_month: int) -> str:
    """Temporada de una fecha, con el mes en que empieza cada una."""
    start = now.year if now.month >= first_month else now.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def season_months(season: str, first_month: int) -> tuple[str, ...]:
    """Los once meses de la temporada desde `first_month`, como AAAAMM."""
    start = int(str(season).split("-", 1)[0])
    year, month = start, first_month
    months: list[str] = []
    for _ in range(11):
        months.append(f"{year:04d}{month:02d}")
        month += 1
        if month > 12:
            month = 1
            year += 1
    return tuple(months)


def _logo_source(raw: object) -> str | None:
    if isinstance(raw, str):
        return raw or None
    if isinstance(raw, (list, tuple)):
        for item in raw:
            href = _logo_source(item)
            if href:
                return href
    if isinstance(raw, dict):
        for key in ("href", "url"):
            value = raw.get(key)
            if isinstance(value, str) and value:
                return value
    return None


def espn_logo(team_id: str, raw: object) -> str | None:
    """URL combinada del escudo, solo si el logo de origen es de ESPN."""
    source = _logo_source(raw)
    if not source:
        return None
    try:
        host = urlsplit(source).hostname
    except ValueError:
        return None
    if host != "a.espncdn.com":
        return None
    return (
        "https://a.espncdn.com/combiner/i?img=/i/teamlogos/soccer/500/"
        f"{team_id}.png&h=80&w=80"
    )


def _parse_dt(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _int_or_none(value: object) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _competitor_fields(competitor: dict) -> tuple[str, str, str | None, int | None]:
    team = competitor.get("team") or {}
    team_id = str(competitor.get("id") or team.get("id") or "")
    name = (
        team.get("displayName")
        or team.get("name")
        or team.get("shortDisplayName")
        or team_id
    )
    logo = espn_logo(team_id, team.get("logo") or team.get("logos"))
    return team_id, str(name), logo, _int_or_none(competitor.get("score"))


def _parse_goals(
    details: object, match_id: str, home_id: str, away_id: str
) -> tuple[dict[str, Any], ...]:
    goals: list[dict[str, Any]] = []
    if not isinstance(details, list):
        return ()
    for detail in details:
        if not isinstance(detail, dict):
            continue
        if not detail.get("scoringPlay") or detail.get("shootout"):
            continue
        try:
            clock = detail.get("clock")
            minute = clock.get("displayValue") if isinstance(clock, dict) else None
            if minute is None or str(minute).strip() == "":
                raise ValueError("gol sin minuto")
            team = detail.get("team")
            team_id = str(team.get("id")) if isinstance(team, dict) else ""
            if team_id == home_id:
                side = "home"
            elif team_id == away_id:
                side = "away"
            else:
                raise ValueError(f"gol con equipo desconocido: {team_id!r}")
            athletes = detail.get("athletesInvolved") or []
            player = ""
            if isinstance(athletes, list) and athletes:
                first = athletes[0] if isinstance(athletes[0], dict) else {}
                player = (
                    first.get("shortName")
                    or first.get("displayName")
                    or first.get("fullName")
                    or ""
                )
            goals.append(
                {
                    "minute": str(minute),
                    "player": str(player),
                    "side": side,
                    "penalty": bool(detail.get("penaltyKick")),
                    "own": bool(detail.get("ownGoal")),
                }
            )
        except Exception as exc:
            _LOGGER.warning(
                "Gol descartado en el partido %s: %s", match_id, exc
            )
    return tuple(goals)


def _parse_event(event: dict, season: str, start_year: int) -> MatchData | None:
    """Un partido del marcador; None si es de otra temporada o está incompleto."""
    event_season = event.get("season")
    if not isinstance(event_season, dict):
        return None
    if _int_or_none(event_season.get("year")) != start_year:
        return None
    event_id = str(event.get("id") or "")
    competitions = event.get("competitions")
    if not event_id or not isinstance(competitions, list) or not competitions:
        return None
    competition = competitions[0]
    if not isinstance(competition, dict):
        return None
    status = competition.get("status") or event.get("status") or {}
    status_type = status.get("type") if isinstance(status, dict) else {}
    if not isinstance(status_type, dict):
        status_type = {}
    state = str(status_type.get("state") or "")
    status_name = str(status_type.get("name") or "")
    kickoff_dt = _parse_dt(
        event.get("date")
        or competition.get("date")
        or competition.get("startDate")
    )
    if kickoff_dt is None:
        _LOGGER.warning("Partido %s sin fecha válida; se salta", event_id)
        return None

    competitors = competition.get("competitors")
    if not isinstance(competitors, list):
        return None
    home = next(
        (
            item
            for item in competitors
            if isinstance(item, dict)
            and item.get("homeAway") == "home"
        ),
        None,
    )
    away = next(
        (
            item
            for item in competitors
            if isinstance(item, dict)
            and item.get("homeAway") == "away"
        ),
        None,
    )
    if home is None or away is None:
        _LOGGER.warning("Partido %s sin local o visitante", event_id)
        return None
    home_id, home_name, home_logo, home_score = _competitor_fields(home)
    away_id, away_name, away_logo, away_score = _competitor_fields(away)
    if status_name in _NOT_PLAYED:
        state = "pre"
    if state == "pre":
        home_score = None
        away_score = None
    elif home_score is None or away_score is None:
        raise ValueError("partido empezado sin marcador válido")
    goals = _parse_goals(
        competition.get("details"), event_id, home_id, away_id
    )
    return MatchData(
        id=event_id,
        season=season,
        kickoff=kickoff_dt.isoformat(),
        time_valid=bool(competition.get("timeValid", True)),
        state=state,
        status=status_name,
        home_id=home_id,
        home_name=home_name,
        home_logo=home_logo,
        away_id=away_id,
        away_name=away_name,
        away_logo=away_logo,
        home_score=home_score,
        away_score=away_score,
        goals=goals,
        stage=str(event_season.get("slug") or ""),
    )


def parse_scoreboard(data: object, season: str) -> tuple[MatchData, ...]:
    """Partidos de la temporada del marcador de ESPN."""
    if not isinstance(data, dict):
        raise VideoSourceError("El marcador de ESPN no es un objeto JSON")
    start_year = int(str(season).split("-", 1)[0])
    events = data.get("events")
    if not isinstance(events, list):
        return ()

    matches: list[MatchData] = []
    for event in events:
        try:
            match = _parse_event(event, season, start_year)
        except (AttributeError, TypeError, ValueError) as exc:
            _LOGGER.warning("Partido de ESPN descartado: %s", exc)
            continue
        if match is not None:
            matches.append(match)
    return tuple(matches)


def _team_lookup(teams: object) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for team in teams or ():
        for form in getattr(team, "names", ()):
            lookup[normalize_name(form)] = team.id
    return lookup


def derive_rounds(matches: object, stages: object) -> dict[str, int]:
    """Jornada de cada partido por id, según las fases configuradas.

    Las fases con `round` lo dan tal cual. La fase sin `round` se reparte en
    grupos por fechas: más de 3 días abre grupo nuevo y un grupo de menos de
    6 partidos se une al anterior.
    """
    by_slug: dict[str, object] = {}
    for stage in stages or ():
        slug = getattr(stage, "slug", None)
        if isinstance(slug, str):
            by_slug[slug] = stage

    result: dict[str, int] = {}
    league: dict[str, list[tuple[datetime, str]]] = {}
    for match in matches or ():
        if isinstance(match, dict):
            match_id = str(match.get("id") or "")
            stage_slug = str(match.get("stage") or "")
            kickoff = match.get("kickoff")
        else:
            match_id = str(getattr(match, "id", "") or "")
            stage_slug = str(getattr(match, "stage", "") or "")
            kickoff = getattr(match, "kickoff", None)
        stage = by_slug.get(stage_slug)
        if not match_id or stage is None:
            continue
        round_no = getattr(stage, "round", None)
        if round_no is not None:
            result[match_id] = int(round_no)
            continue
        parsed = _parse_dt(kickoff)
        if parsed is None:
            continue
        league.setdefault(stage_slug, []).append((parsed, match_id))

    for stage in stages or ():
        if getattr(stage, "round", None) is not None:
            continue
        slug = getattr(stage, "slug", "")
        items = league.get(slug, [])
        if not items:
            continue
        items.sort(key=lambda item: (item[0], item[1]))
        groups: list[list[str]] = []
        previous_day = None
        for parsed, match_id in items:
            day = parsed.date()
            if previous_day is None or (day - previous_day).days > 3:
                groups.append([])
            groups[-1].append(match_id)
            previous_day = day
        merged: list[list[str]] = []
        for group in groups:
            if len(group) < 6 and merged:
                merged[-1].extend(group)
            else:
                merged.append(list(group))
        for number, group in enumerate(merged, start=1):
            for match_id in group:
                result[match_id] = number
    return result


def parse_rounds(data: object, teams: object) -> dict[tuple[str, str], int]:
    """Jornada de cada pareja (local, visitante) segun openfootball."""
    if not isinstance(data, dict):
        raise VideoSourceError("El calendario de openfootball no es un objeto")
    lookup = _team_lookup(teams)
    matches = data.get("matches")
    if not isinstance(matches, list):
        return {}
    rounds: dict[tuple[str, str], int] = {}
    for match in matches:
        if not isinstance(match, dict):
            continue
        home = lookup.get(normalize_name(match.get("team1") or ""))
        away = lookup.get(normalize_name(match.get("team2") or ""))
        if not home or not away:
            continue
        found = re.search(r"Matchday\s+(\d+)", str(match.get("round") or ""))
        if not found:
            continue
        rounds[(home, away)] = int(found.group(1))
    return rounds


def _stat_value(stats: dict[str, object], name: str) -> int:
    value = stats.get(name)
    if value is None or value == "":
        return 0
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def parse_standings(data: object) -> list[dict[str, Any]]:
    """Clasificación de ESPN ordenada por puesto."""
    if not isinstance(data, dict):
        raise VideoSourceError("La clasificación de ESPN no es un objeto")
    entries = None
    children = data.get("children")
    if isinstance(children, list):
        for child in children:
            if not isinstance(child, dict):
                continue
            standings = child.get("standings")
            if isinstance(standings, dict) and isinstance(
                standings.get("entries"), list
            ):
                entries = standings["entries"]
                break
    if entries is None:
        standings = data.get("standings")
        if isinstance(standings, dict) and isinstance(
            standings.get("entries"), list
        ):
            entries = standings["entries"]
    if not isinstance(entries, list) or not entries:
        raise VideoSourceError("ESPN no trae la clasificación")

    result: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        team = entry.get("team") or {}
        if not isinstance(team, dict):
            continue
        team_id = str(team.get("id") or "")
        stats = {
            str(item.get("name")): item.get("value")
            for item in entry.get("stats") or ()
            if isinstance(item, dict) and item.get("name")
        }
        note_raw = entry.get("note")
        note = None
        if isinstance(note_raw, dict):
            description = note_raw.get("description")
            note = str(description) if description is not None else None
        result.append(
            {
                "rank": _stat_value(stats, "rank"),
                "team_id": team_id,
                "team": str(
                    team.get("displayName")
                    or team.get("name")
                    or team_id
                ),
                "logo": espn_logo(
                    team_id, team.get("logos") or team.get("logo")
                ),
                "played": _stat_value(stats, "gamesPlayed"),
                "wins": _stat_value(stats, "wins"),
                "draws": _stat_value(stats, "ties"),
                "losses": _stat_value(stats, "losses"),
                "goals_for": _stat_value(stats, "pointsFor"),
                "goals_against": _stat_value(stats, "pointsAgainst"),
                "diff": _stat_value(stats, "pointDifferential"),
                "points": _stat_value(stats, "points"),
                "note": note,
            }
        )
    result.sort(key=lambda item: item["rank"])
    return result


def parse_initial_data(html: str) -> dict:
    """JSON de `var ytInitialData = ...;` dentro de una página de YouTube."""
    if not isinstance(html, str):
        raise VideoSourceError("La página de YouTube no es texto")
    found = _INITIAL_DATA_RE.search(html)
    if not found:
        raise VideoSourceError("La página no trae ytInitialData")
    tail = html[found.end():].lstrip()
    try:
        data, _end = json.JSONDecoder().raw_decode(tail)
    except (json.JSONDecodeError, ValueError) as exc:
        raise VideoSourceError(
            f"ytInitialData no es JSON válido: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise VideoSourceError("ytInitialData no es un objeto JSON")
    return data


def _walk(value: object) -> Iterator[dict]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _text_from_runs(value: object) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, dict):
        return ""
    if isinstance(value.get("simpleText"), str):
        return value["simpleText"]
    runs = value.get("runs")
    if isinstance(runs, list):
        return "".join(
            str(run.get("text") or "")
            for run in runs
            if isinstance(run, dict)
        )
    if isinstance(value.get("content"), str):
        return value["content"]
    return ""


def _lockup_title(lockup: dict) -> str:
    metadata = lockup.get("metadata")
    if not isinstance(metadata, dict):
        return ""
    view = metadata.get("lockupMetadataViewModel")
    if not isinstance(view, dict):
        return ""
    return _text_from_runs(view.get("title"))


def parse_videos(html: str) -> list[Video]:
    """Vídeos de una búsqueda, un canal o una lista de YouTube."""
    data = parse_initial_data(html)
    videos: list[Video] = []
    for node in _walk(data):
        renderer = node.get("videoRenderer")
        if isinstance(renderer, dict):
            video_id = str(renderer.get("videoId") or "")
            title = _text_from_runs(renderer.get("title"))
            if _VIDEO_ID_RE.fullmatch(video_id) and title:
                videos.append(Video(id=video_id, title=title))
        playlist_video = node.get("playlistVideoRenderer")
        if isinstance(playlist_video, dict):
            video_id = str(playlist_video.get("videoId") or "")
            title = _text_from_runs(playlist_video.get("title"))
            if _VIDEO_ID_RE.fullmatch(video_id) and title:
                videos.append(Video(id=video_id, title=title))
        lockup = node.get("lockupViewModel")
        if isinstance(lockup, dict) and (
            lockup.get("contentType") == "LOCKUP_CONTENT_TYPE_VIDEO"
        ):
            video_id = str(lockup.get("contentId") or "")
            title = _lockup_title(lockup)
            if _VIDEO_ID_RE.fullmatch(video_id) and title:
                videos.append(Video(id=video_id, title=title))
    return videos


def parse_playlists(html: str) -> list[tuple[str, str]]:
    """Listas de reproducción de una página de YouTube: (id, título)."""
    data = parse_initial_data(html)
    playlists: list[tuple[str, str]] = []
    for node in _walk(data):
        lockup = node.get("lockupViewModel")
        if isinstance(lockup, dict) and (
            lockup.get("contentType") == "LOCKUP_CONTENT_TYPE_PLAYLIST"
        ):
            playlist_id = str(lockup.get("contentId") or "")
            title = _lockup_title(lockup)
            if playlist_id and title:
                playlists.append((playlist_id, title))
        renderer = node.get("playlistRenderer")
        if isinstance(renderer, dict):
            playlist_id = str(renderer.get("playlistId") or "")
            title = _text_from_runs(renderer.get("title"))
            if playlist_id and title:
                playlists.append((playlist_id, title))
    return playlists


def match_embed_title(
    title: str, suffix: str
) -> tuple[str, str, int, int] | None:
    """Equipos y marcador de un título de DAZN que acaba en `suffix`."""
    if not isinstance(title, str) or not isinstance(suffix, str) or not suffix:
        return None
    text = title.strip()
    if not text.endswith(suffix):
        return None
    prefix = text[: -len(suffix)]
    if not re.search(r"\bresumen\b", prefix, re.I):
        return None
    found = re.match(
        r"^(?P<home>.+?)\s+vs\.?\s+(?P<away>.+?)\s*"
        r"\(\s*(?P<home_score>\d+)\s*-\s*(?P<away_score>\d+)\s*\)\s*\|",
        text,
        re.I,
    )
    if not found:
        return None
    home = found.group("home").strip()
    away = found.group("away").strip()
    if not home or not away:
        return None
    return (
        home,
        away,
        int(found.group("home_score")),
        int(found.group("away_score")),
    )


def match_link_title(
    title: str, suffix: str
) -> tuple[str, str, int, int] | None:
    """Equipos y marcador de un título de LaLiga que acaba en `suffix`."""
    if not isinstance(title, str) or not isinstance(suffix, str) or not suffix:
        return None
    text = title.strip()
    if not text.endswith(suffix):
        return None
    body = text[: -len(suffix)].rstrip()
    if not body.endswith("|"):
        return None
    body = body[:-1].strip()
    found = re.match(
        r"^(?P<home>.+?)\s+(?P<home_score>\d+)\s*-\s*"
        r"(?P<away_score>\d+)\s+(?P<away>.+)$",
        body,
    )
    if not found:
        return None
    home = found.group("home").strip()
    away = found.group("away").strip()
    if not home or not away:
        return None
    return (
        home,
        away,
        int(found.group("home_score")),
        int(found.group("away_score")),
    )


def published_at(watch_html: str) -> datetime | None:
    """Fecha de publicación del vídeo según su página de watch."""
    if not isinstance(watch_html, str):
        return None
    found = _PUBLISH_DATE_RE.search(watch_html)
    if not found:
        return None
    return _parse_dt(found.group(1).replace("\\/", "/"))


def published_is_date_only(watch_html: str) -> bool:
    """¿La fecha de publicación viene sin hora (solo el día)?"""
    if not isinstance(watch_html, str):
        return False
    found = _PUBLISH_DATE_RE.search(watch_html)
    if not found:
        return False
    raw = found.group(1).replace("\\/", "/").strip()
    return "T" not in raw and " " not in raw and ":" not in raw


def embeddable(embed_html: str) -> bool:
    """¿La página de embed dice que el vídeo se puede reproducir (OK)?"""
    if not isinstance(embed_html, str):
        return False
    for found in _PLAYABILITY_RE.finditer(embed_html):
        if _OK_STATUS_RE.search(found.group("body")):
            return True
    return False


class VideoClient:
    """Peticiones de las fuentes de vídeo con el cliente protegido dado."""

    def __init__(self, http: object) -> None:
        self._http = http

    def _get(self, url: str, headers: dict[str, str]) -> str:
        response = self._http.get(url, headers=headers)
        status = getattr(response, "status_code", 200)
        if status is not None and status != 200:
            raise VideoSourceError(f"HTTP {status} al descargar {url}")
        return response.text

    def _get_json(self, url: str, headers: dict[str, str]) -> dict:
        text = self._get(url, headers)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise VideoSourceError(
                f"Respuesta no válida de {url}: {exc}"
            ) from exc
        if not isinstance(data, dict):
            raise VideoSourceError(f"Respuesta no es un objeto: {url}")
        return data

    def scoreboard(self, espn: str, month: str) -> dict:
        url = (
            "https://site.api.espn.com/apis/site/v2/sports/soccer/"
            f"{espn}/scoreboard?dates={month}&limit=100"
        )
        return self._get_json(url, _ESPN_HEADERS)

    def standings(self, espn: str) -> dict:
        url = (
            "https://site.api.espn.com/apis/v2/sports/soccer/"
            f"{espn}/standings"
        )
        return self._get_json(url, _ESPN_HEADERS)

    def rounds(self, url: str) -> dict:
        return self._get_json(url, {})

    def youtube_search(self, handle: str, query: str) -> str:
        encoded = urlencode({"query": query})
        url = f"https://www.youtube.com/@{handle}/search?{encoded}"
        return self._get(url, _YOUTUBE_HEADERS)

    def youtube_watch(self, video_id: str) -> str:
        return self._get(
            f"https://www.youtube.com/watch?v={video_id}",
            _YOUTUBE_HEADERS,
        )

    def youtube_embed(self, video_id: str, site_url: str) -> str:
        headers = dict(_YOUTUBE_HEADERS)
        headers["Referer"] = site_url
        return self._get(
            f"https://www.youtube-nocookie.com/embed/{video_id}", headers
        )

    def youtube_playlists(self, handle: str) -> str:
        return self._get(
            f"https://www.youtube.com/@{handle}/playlists",
            _YOUTUBE_HEADERS,
        )

    def youtube_playlist(self, playlist_id: str) -> str:
        return self._get(
            f"https://www.youtube.com/playlist?list={playlist_id}",
            _YOUTUBE_HEADERS,
        )
