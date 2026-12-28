#!/usr/bin/env bash
# Applique patches/*.patch sur un clone du code officiel.
# Si patch-base.json existe et que la base n'est pas présente dans un clone superficiel,
# tente de récupérer le tag de base afin que `git apply --3way` dispose des blobs d'origine.
# Usage : scripts/apply_patch.sh <dossier-du-clone-amont>
set -euo pipefail

SRC="${1:?Usage: $0 <dossier-du-clone-amont>}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

shopt -s nullglob
patches=("$ROOT"/patches/*.patch)
if [ ${#patches[@]} -eq 0 ]; then
  echo "ERREUR : aucun patch dans $ROOT/patches" >&2
  exit 1
fi

ensure_base_objects() {
  local base_json="$ROOT/patch-base.json"
  [ -f "$base_json" ] || return 0
  local base_tag base_sha
  base_tag="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("base_tag",""))' "$base_json")"
  base_sha="$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("base_sha",""))' "$base_json")"
  [ -n "$base_tag" ] || return 0
  if [ -n "$base_sha" ] && git -C "$SRC" cat-file -e "${base_sha}^{commit}" 2>/dev/null; then
    return 0
  fi
  if git -C "$SRC" remote get-url origin >/dev/null 2>&1; then
    echo "==> Récupération du tag de base $base_tag pour activer la fusion 3-way"
    git -C "$SRC" fetch --no-tags --depth 1 origin "refs/tags/$base_tag:refs/tags/$base_tag" || true
  fi
}

for p in "${patches[@]}"; do
  echo "==> Application de $(basename "$p")"
  check_err="$(mktemp)"
  if git -C "$SRC" apply --check --whitespace=nowarn "$p" 2>"$check_err"; then
    rm -f "$check_err"
    git -C "$SRC" apply --whitespace=nowarn "$p"
  else
    echo "Application directe impossible pour $(basename "$p") :" >&2
    cat "$check_err" >&2
    rm -f "$check_err"
    ensure_base_objects
    echo "==> Tentative de fusion 3-way pour $(basename "$p")"
    if git -C "$SRC" apply --3way --whitespace=nowarn "$p"; then
      if git -C "$SRC" diff --name-only --diff-filter=U | grep -q .; then
        echo "ERREUR : conflits lors de la fusion 3-way de $(basename "$p") :" >&2
        git -C "$SRC" diff --name-only --diff-filter=U >&2
        exit 1
      fi
      # Remettre l'index au propre (sans perdre les modifications du working tree)
      git -C "$SRC" reset -q HEAD -- . || true
    else
      echo "ERREUR : le patch $(basename "$p") ne s'applique plus sur cette version amont." >&2
      echo "Il faut le régénérer (voir README, section « Mettre à jour le patch »)." >&2
      exit 1
    fi
  fi
done

git -C "$SRC" diff --check
echo "Patch(s) appliqué(s) avec succès."
