#!/usr/bin/env bash
# Régénère le patch de manière non destructive (index Git temporaire depuis HEAD,
# remplacement atomique) à partir d'un clone local de travail.
# Usage : scripts/regen_patch.sh <dossier-du-clone-de-travail> [chemin-patch-sortie]
set -euo pipefail

SRC="${1:?Usage: $0 <dossier-du-clone-de-travail> [chemin-patch-sortie]}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [ -n "${2:-}" ]; then
  OUT="$2"
elif [ -f "$ROOT/patch-base.json" ]; then
  REL_PATCH="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("patch_file",""))' "$ROOT/patch-base.json")"
  OUT="$ROOT/${REL_PATCH:-patches/fdroid-timer.patch}"
else
  OUT="$ROOT/patches/fdroid-timer.patch"
fi

if ! git -C "$SRC" rev-parse --verify HEAD >/dev/null 2>&1; then
  echo "ERREUR : $SRC n'est pas un dépôt Git valide." >&2
  exit 1
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

# Initialise un index temporaire proprement depuis HEAD (indépendant du cwd et du staging réel).
TMP_INDEX="$TMP_DIR/index"
GIT_INDEX_FILE="$TMP_INDEX" git -C "$SRC" read-tree HEAD
GIT_INDEX_FILE="$TMP_INDEX" git -C "$SRC" add -A

TMP_PATCH="$TMP_DIR/generated.patch"
GIT_INDEX_FILE="$TMP_INDEX" git -C "$SRC" diff --cached --binary --full-index > "$TMP_PATCH"

if [ ! -s "$TMP_PATCH" ]; then
  echo "ERREUR : le patch généré est vide (aucune modification détectée dans $SRC)." >&2
  exit 1
fi

# Vérifie que le patch généré s'applique proprement sur une archive vierge de HEAD.
VERIFY_DIR="$TMP_DIR/verify"
mkdir -p "$VERIFY_DIR"
git -C "$SRC" archive HEAD | tar -x -C "$VERIFY_DIR"
git -C "$VERIFY_DIR" init -q
git -C "$VERIFY_DIR" apply --check --whitespace=nowarn "$TMP_PATCH"

mkdir -p "$(dirname "$OUT")"
mv -f "$TMP_PATCH" "$OUT"
COUNT="$(grep -c '^diff --git' "$OUT")"
BASE_SHA="$(git -C "$SRC" rev-parse HEAD)"
echo "Patch régénéré et vérifié : $OUT ($COUNT fichiers, base HEAD=$BASE_SHA)"
