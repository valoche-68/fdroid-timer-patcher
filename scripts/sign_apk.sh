#!/usr/bin/env bash
# Signe un APK release non signé avec la clé du patcher, vérifie l'alignement 16 Ko,
# contrôle strictement le certificat et les métadonnées aapt2.
# Usage : scripts/sign_apk.sh <apk-non-signe> <apk-signe-sortie>
# Env   : KEY_JKS (base64), ALIAS, ANDROID_KEY_PASSWORD, ANDROID_STORE_PASSWORD,
#         EXPECTED_CERT_SHA256 (obligatoire, empreinte attendue sans ':' en minuscules),
#         EXPECTED_PACKAGE (optionnel), EXPECTED_VERSION_CODE (optionnel),
#         EXPECTED_VERSION_NAME (optionnel)
set -euo pipefail

IN="${1:?apk non signé}"
OUT="${2:?apk signé}"

for var in KEY_JKS ALIAS ANDROID_KEY_PASSWORD ANDROID_STORE_PASSWORD EXPECTED_CERT_SHA256; do
  if [ -z "${!var:-}" ]; then
    echo "ERREUR : variable requise manquante : $var" >&2
    exit 1
  fi
done

if [ ! -f "$IN" ]; then
  echo "ERREUR : APK d'entrée introuvable : $IN" >&2
  exit 1
fi

SDK="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
BT="$(ls -d "$SDK"/build-tools/*/ | sort -V | tail -n 1)"
echo "build-tools : $BT"

KS_DIR="$(mktemp -d)"
trap 'rm -rf "$KS_DIR"' EXIT
printf "%s" "$KEY_JKS" | base64 -d > "$KS_DIR/key.jks"
chmod 600 "$KS_DIR/key.jks"

ALIGNED="$KS_DIR/aligned.apk"
"$BT/zipalign" -f -P 16 4 "$IN" "$ALIGNED"

"$BT/apksigner" sign \
  --ks "$KS_DIR/key.jks" \
  --ks-key-alias "$ALIAS" \
  --ks-pass env:ANDROID_STORE_PASSWORD \
  --key-pass env:ANDROID_KEY_PASSWORD \
  --v4-signing-enabled false \
  --out "$OUT" \
  "$ALIGNED"

"$BT/zipalign" -c -P 16 4 "$OUT"
echo "Alignement 16 Ko vérifié."

CERTS="$("$BT/apksigner" verify --verbose --print-certs "$OUT" 2>&1)"
echo "$CERTS"

# Vérifier exactement un certificat signataire conforme à EXPECTED_CERT_SHA256
# (compatible build-tools <= 36 « Signer #1 certificate SHA-256 » et 37+ « V3.0 Signer: certificate SHA-256 »).
SHA_LIST="$(echo "$CERTS" | grep -i -E 'certificate SHA-?256' | grep -Eo '[0-9a-fA-F]{64}|([0-9a-fA-F]{2}:){31}[0-9a-fA-F]{2}' | tr -d ':' | tr '[:upper:]' '[:lower:]' | sort -u || true)"
COUNT="$(echo "$SHA_LIST" | grep -c . || true)"
GOT="$(echo "$SHA_LIST" | head -n 1)"
if [ "$COUNT" -ne 1 ] || [ "$GOT" != "$EXPECTED_CERT_SHA256" ]; then
  echo "ERREUR : certificat inattendu (count=$COUNT, got='$GOT' != expected='$EXPECTED_CERT_SHA256')" >&2
  exit 1
fi
echo "Certificat de signature conforme ($GOT)."

BADGING="$("$BT/aapt2" dump badging "$OUT" | awk 'NR==1 { print }')"
echo "$BADGING"
if [ -n "${EXPECTED_PACKAGE:-}" ] && ! echo "$BADGING" | grep -Fq "name='${EXPECTED_PACKAGE}'"; then
  echo "ERREUR : applicationId inattendu (attendu '${EXPECTED_PACKAGE}')" >&2
  exit 1
fi
if [ -n "${EXPECTED_VERSION_CODE:-}" ] && ! echo "$BADGING" | grep -Fq "versionCode='${EXPECTED_VERSION_CODE}'"; then
  echo "ERREUR : versionCode inattendu (attendu '${EXPECTED_VERSION_CODE}')" >&2
  exit 1
fi
if [ -n "${EXPECTED_VERSION_NAME:-}" ] && ! echo "$BADGING" | grep -Fq "versionName='${EXPECTED_VERSION_NAME}'"; then
  echo "ERREUR : versionName inattendu (attendu '${EXPECTED_VERSION_NAME}')" >&2
  exit 1
fi
echo "Métadonnées APK vérifiées avec succès."
