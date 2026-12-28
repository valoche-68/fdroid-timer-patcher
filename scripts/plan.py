#!/usr/bin/env python3
"""Décide s'il faut construire une nouvelle release patchée ou réconcilier state.json.

Entrées (variables d'environnement) :
  APP_NAME           Nom affiché dans le titre de release (ex. "Droid-ify")
  APK_PREFIX         Préfixe du fichier APK (ex. "droidify")
  UPSTREAM_KIND      "github-release" (releases/latest GitHub) ou "git-tags" (tags stables X.Y.Z)
  UPSTREAM_REPO      "owner/repo" GitHub (pour github-release)
  UPSTREAM_GIT       URL git clonable (pour git-tags)
  GITHUB_REPOSITORY  "owner/repo" du dépôt patcher (pour vérifier les releases publiées)
  INPUT_UPSTREAM_TAG Tag forcé (optionnel, doit respecter X.Y.Z ou vX.Y.Z)
  INPUT_BUMP_TYPE    auto | minor | patch
  INPUT_FORCE_BUILD  true | false
  GH_TOKEN           Jeton GitHub (API GitHub)

Sorties (GITHUB_OUTPUT) : should_build, reconcile_state, upstream_tag, patch_version,
build_index, release_tag, release_title, apk_name, last_version_code.
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

STABLE_TAG = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
RELEASE_TAG_RE = re.compile(r"^(v?\d+\.\d+\.\d+)-patch-v(\d+\.\d+\.\d+)$")
VERSION_CODE_RE = re.compile(r"versionCode\s*:\s*`(\d+)`")
VALID_BUMP_TYPES = {"auto", "minor", "patch"}


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def parse_semver(tag: str) -> tuple[int, int, int]:
    m = STABLE_TAG.match(tag.strip())
    if not m:
        raise ValueError(f"Tag non stable refusé (attendu X.Y.Z ou vX.Y.Z) : {tag!r}")
    return tuple(int(part) for part in m.groups())  # type: ignore[return-value]


def parse_patch_semver(version: str) -> tuple[int, int, int]:
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)$", version.strip())
    if not m:
        raise ValueError(f"patch_version invalide : {version!r}")
    return tuple(int(part) for part in m.groups())  # type: ignore[return-value]


def github_api_get(url: str, token: str = "") -> tuple[int, dict | None]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "timer-patcher",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return 404, None
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        raise RuntimeError(f"Erreur API GitHub HTTP {e.code} sur {url}: {body}") from e


def latest_github_release(repo: str, token: str = "") -> str:
    status, rel = github_api_get(f"https://api.github.com/repos/{repo}/releases/latest", token)
    if status != 200 or not rel:
        raise RuntimeError(f"Impossible de trouver la dernière release stable de {repo} (HTTP {status}).")
    if rel.get("prerelease") or rel.get("draft"):
        raise RuntimeError("La dernière release amont est une pré-release/brouillon : ignorée.")
    tag = str(rel["tag_name"]).strip()
    parse_semver(tag)
    return tag


def latest_stable_git_tag(url: str) -> str:
    out = subprocess.run(
        ["git", "ls-remote", "--tags", "--refs", url],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    ).stdout
    tags = []
    for line in out.splitlines():
        tag = line.split("refs/tags/", 1)[-1].strip()
        m = STABLE_TAG.match(tag)
        if m:
            tags.append((tuple(map(int, m.groups())), tag))
    if not tags:
        raise RuntimeError(f"Aucun tag stable trouvé sur {url}")
    return max(tags)[1]


def fetch_latest_published_release(patcher_repo: str, token: str = "") -> dict | None:
    """Retourne la dernière release publiée du patcher, ou None si aucune (HTTP 404)."""
    if not patcher_repo:
        return None
    status, data = github_api_get(
        f"https://api.github.com/repos/{patcher_repo}/releases/latest",
        token,
    )
    if status == 404:
        return None
    return data


def fetch_published_release(patcher_repo: str, release_tag: str, token: str = "") -> dict | None:
    if not patcher_repo:
        return None
    encoded = urllib.parse.quote(release_tag, safe="")
    status, data = github_api_get(
        f"https://api.github.com/repos/{patcher_repo}/releases/tags/{encoded}",
        token,
    )
    if status == 404:
        return None
    return data


def _release_is_ahead(latest_release: dict, state: dict, apk_prefix: str) -> dict | None:
    """Si la dernière release publiée sur GitHub est en avance sur state.json (push state.json échoué),
    retourne ses métadonnées normalisées (et vérifie que ses 2 fichiers sont bien présents).
    """
    if latest_release.get("draft", False):
        return None
    tag_name = str(latest_release.get("tag_name", "")).strip()
    m = RELEASE_TAG_RE.match(tag_name)
    if not m:
        return None
    rel_upstream, rel_patch = m.group(1), m.group(2)

    state_upstream = str(state.get("last_upstream_tag", "")).strip()
    state_patch = str(state.get("patch_version", "0.0.0")).strip()
    state_index = int(state.get("build_index", 0))
    state_code = int(state.get("last_version_code", 0))

    rel_key = (parse_semver(rel_upstream), parse_patch_semver(rel_patch))
    state_key = (
        parse_semver(state_upstream) if state_upstream else (0, 0, 0),
        parse_patch_semver(state_patch),
    )
    if rel_key <= state_key:
        return None

    expected_apk = f"{apk_prefix}-{rel_upstream}-patch-v{rel_patch}.apk"
    asset_names = {a.get("name", "") for a in latest_release.get("assets", [])}
    expected_assets = {expected_apk, "SHA256SUMS.txt"}
    if not expected_assets.issubset(asset_names):
        missing = sorted(expected_assets - asset_names)
        raise RuntimeError(
            f"La dernière release publiée {tag_name} est en avance sur state.json mais incomplète "
            f"(fichiers manquants : {missing}). Supprimez ou corrigez cette release avant de relancer."
        )

    body = str(latest_release.get("body") or "")
    m_code = VERSION_CODE_RE.search(body)
    rel_code = int(m_code.group(1)) if m_code else state_code
    if rel_upstream != state_upstream:
        rel_index = rel_code % 100 if m_code else 0
    else:
        rel_index = (rel_code % 100) if m_code else (state_index + 1)

    return {
        "upstream_tag": rel_upstream,
        "patch_version": rel_patch,
        "build_index": rel_index,
        "version_code": max(rel_code, state_code),
        "release_tag": tag_name,
        "apk_name": expected_apk,
    }


def compute_plan(
    state: dict,
    *,
    app_name: str,
    apk_prefix: str,
    target_tag: str,
    bump_type: str,
    force_build: bool,
    existing_release: dict | None = None,
    latest_published_release: dict | None = None,
) -> dict:
    if bump_type not in VALID_BUMP_TYPES:
        raise ValueError(f"bump_type invalide : {bump_type!r} (attendu: {sorted(VALID_BUMP_TYPES)})")

    target_ver = parse_semver(target_tag)

    # 1. Vérifier d'abord si une release déjà publiée sur GitHub est en avance sur state.json
    #    (cas d'un push state.json ayant échoué après publication réussie).
    ahead = (
        _release_is_ahead(latest_published_release, state, apk_prefix)
        if latest_published_release is not None
        else None
    )

    if ahead is not None:
        ahead_ver = parse_semver(ahead["upstream_tag"])
        if target_ver < ahead_ver:
            raise ValueError(
                f"Régression de version amont refusée : cible {target_tag} < dernière release publiée {ahead['upstream_tag']}."
            )
        if not force_build and target_tag == ahead["upstream_tag"]:
            # La dernière release publiée couvre déjà la cible : réconcilier state.json sans reconstruire.
            return {
                "should_build": False,
                "reconcile_state": True,
                "upstream_tag": ahead["upstream_tag"],
                "patch_version": ahead["patch_version"],
                "build_index": ahead["build_index"],
                "release_tag": ahead["release_tag"],
                "release_title": f"{app_name} {ahead['upstream_tag']} - patch v{ahead['patch_version']}",
                "apk_name": ahead["apk_name"],
                "last_version_code": ahead["version_code"],
            }
        # Sinon (force_build ou version amont encore plus récente) : baser le calcul sur la release
        # effectivement publiée pour garantir un patch_version et un versionCode strictement croissants.
        last_upstream = ahead["upstream_tag"]
        current_patch = ahead["patch_version"]
        last_index = ahead["build_index"]
        last_version_code = ahead["version_code"]
    else:
        last_upstream = str(state.get("last_upstream_tag", "")).strip()
        current_patch = str(state.get("patch_version", "0.0.0")).strip()
        last_index = int(state.get("build_index", 0))
        last_version_code = int(state.get("last_version_code", 0))

    if last_upstream:
        last_ver = parse_semver(last_upstream)
        if target_ver < last_ver:
            raise ValueError(
                f"Régression de version amont refusée : cible {target_tag} < dernier tag {last_upstream}."
            )

    major, minor, patch = parse_patch_semver(current_patch)

    new_upstream = target_tag != last_upstream
    should_build = force_build or new_upstream

    if bump_type == "minor" or (bump_type == "auto" and new_upstream):
        next_patch = f"{major}.{minor + 1}.0"
    else:
        next_patch = f"{major}.{minor}.{patch + 1}"

    build_index = 0 if new_upstream else last_index + 1
    if should_build and build_index > 99:
        raise ValueError("build_index > 99 pour cette version amont : versionCode saturé.")

    release_tag = f"{target_tag}-patch-v{next_patch}"
    release_title = f"{app_name} {target_tag} - patch v{next_patch}"
    apk_name = f"{apk_prefix}-{target_tag}-patch-v{next_patch}.apk"
    reconcile_state = False

    if should_build and existing_release is not None and not existing_release.get("draft", False):
        asset_names = {a.get("name", "") for a in existing_release.get("assets", [])}
        expected_assets = {apk_name, "SHA256SUMS.txt"}
        if expected_assets.issubset(asset_names):
            should_build = False
            reconcile_state = True
        else:
            missing = sorted(expected_assets - asset_names)
            raise RuntimeError(
                f"La release publiée {release_tag} existe mais est incomplète (fichiers manquants : {missing}). "
                "Supprimez ou corrigez cette release avant de relancer."
            )

    return {
        "should_build": should_build,
        "reconcile_state": reconcile_state,
        "upstream_tag": target_tag,
        "patch_version": next_patch,
        "build_index": build_index,
        "release_tag": release_tag,
        "release_title": release_title,
        "apk_name": apk_name,
        "last_version_code": last_version_code,
    }


def main() -> None:
    with open("state.json", encoding="utf-8") as f:
        state = json.load(f)

    bump_type = env("INPUT_BUMP_TYPE", "auto") or "auto"
    force_build = env("INPUT_FORCE_BUILD", "false").lower() == "true"
    token = env("GH_TOKEN")

    target_tag = env("INPUT_UPSTREAM_TAG")
    if target_tag:
        parse_semver(target_tag)
    else:
        kind = env("UPSTREAM_KIND")
        if kind == "github-release":
            target_tag = latest_github_release(env("UPSTREAM_REPO"), token)
        elif kind == "git-tags":
            target_tag = latest_stable_git_tag(env("UPSTREAM_GIT"))
        else:
            raise SystemExit(f"UPSTREAM_KIND inconnu : {kind!r}")

    app_name = env("APP_NAME")
    apk_prefix = env("APK_PREFIX")
    patcher_repo = env("GITHUB_REPOSITORY")

    # Toujours consulter la dernière release publiée avant de calculer le prochain numéro
    # afin d'éviter toute collision de versionCode/tag après un échec de push de state.json.
    latest_published = fetch_latest_published_release(patcher_repo, token)

    preview = compute_plan(
        state,
        app_name=app_name,
        apk_prefix=apk_prefix,
        target_tag=target_tag,
        bump_type=bump_type,
        force_build=force_build,
        existing_release=None,
        latest_published_release=latest_published,
    )
    existing_release = (
        fetch_published_release(patcher_repo, preview["release_tag"], token)
        if preview["should_build"]
        else None
    )
    plan = compute_plan(
        state,
        app_name=app_name,
        apk_prefix=apk_prefix,
        target_tag=target_tag,
        bump_type=bump_type,
        force_build=force_build,
        existing_release=existing_release,
        latest_published_release=latest_published,
    )

    print(
        f"Dernier tag state.json : {state.get('last_upstream_tag') or '(aucun)'} "
        f"(patch v{state.get('patch_version', '0.0.0')}, index {state.get('build_index', 0)})"
    )
    if latest_published and not latest_published.get("draft", False):
        print(f"Dernière release GH    : {latest_published.get('tag_name')}")
    print(f"Tag amont cible        : {plan['upstream_tag']}")
    print(f"force_build={force_build}, bump_type={bump_type}")
    print(
        f"Décision : should_build={plan['should_build']} reconcile_state={plan['reconcile_state']} "
        f"-> {plan['release_title']} ({plan['release_tag']}, index={plan['build_index']})"
    )

    with open(os.environ.get("GITHUB_OUTPUT", "/dev/stdout"), "a", encoding="utf-8") as out:
        out.write(f"should_build={'true' if plan['should_build'] else 'false'}\n")
        out.write(f"reconcile_state={'true' if plan['reconcile_state'] else 'false'}\n")
        out.write(f"upstream_tag={plan['upstream_tag']}\n")
        out.write(f"patch_version={plan['patch_version']}\n")
        out.write(f"build_index={plan['build_index']}\n")
        out.write(f"release_tag={plan['release_tag']}\n")
        out.write(f"release_title={plan['release_title']}\n")
        out.write(f"apk_name={plan['apk_name']}\n")
        out.write(f"last_version_code={plan['last_version_code']}\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, subprocess.CalledProcessError) as e:
        print(f"ERREUR : {e}", file=sys.stderr)
        sys.exit(1)
