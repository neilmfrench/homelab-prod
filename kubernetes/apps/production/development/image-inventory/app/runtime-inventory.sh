#!/usr/bin/env bash
set -euo pipefail

: "${DT_URL:?}" "${DT_API_KEY:?}"
NAMESPACE="${NAMESPACE:-development}"
TENANT="${TENANT:-runtime-discovered}"
MAX_NEW_SCANS="${MAX_NEW_SCANS:-10}"
KUBECONFIG_DIR="${KUBECONFIG_DIR:-/kubeconfigs}"

: "${SCAN_API_VERSION:?}"
scan_gv=$SCAN_API_VERSION
scan_group=${scan_gv%/*}

work=$(mktemp -d)
running="$work/running.tsv"
: >"$running"
complete=true

dt() {
  local method=$1 path=$2
  shift 2
  curl -fsS --max-time 30 -X "$method" \
    -H "X-Api-Key: ${DT_API_KEY}" -H "Content-Type: application/json" \
    "$@" "${DT_URL}${path}"
}

urlenc() {
  jq -rn --arg v "$1" '$v | @uri'
}

list_running() {
  local cluster=$1
  shift
  kubectl "$@" get pods --all-namespaces -o json | jq -r --arg c "$cluster" '
    .items[].status
    | ((.initContainerStatuses // []) + (.containerStatuses // []))[]
    | select((.imageID // "") | test("@sha256:[0-9a-f]{64}$"))
    | (.imageID | sub("^[a-z-]+://"; "") | split("@")) as $p
    | (.image | sub("@sha256:[0-9a-f]{64}$"; "")) as $img
    | (if ($img | startswith($p[0] + ":")) then ":" + ($img | ltrimstr($p[0] + ":")) else "" end) as $tag
    | [$c, $p[1], "docker:oci://" + $p[0] + $tag + "@" + $p[1]]
    | @tsv'
}

if ! list_running home >>"$running"; then
  echo "home: listing pods failed" >&2
  complete=false
fi

shopt -s nullglob
for kc in "$KUBECONFIG_DIR"/*.kubeconfig; do
  name=$(basename "$kc" .kubeconfig)
  if ! list_running "$name" --kubeconfig "$kc" --request-timeout=60s >>"$running"; then
    echo "$name: listing pods failed" >&2
    complete=false
  fi
done

sort -t $'\t' -u -k2,2 "$running" >"$work/unique.tsv"
cut -f2 "$work/unique.tsv" >"$work/digests.txt"
echo "running digests: $(wc -l <"$work/digests.txt")"

code=$(curl -sS -o /dev/null -w '%{http_code}' --max-time 30 -H "X-Api-Key: ${DT_API_KEY}" \
  -G --data-urlencode "name=${TENANT}" --data-urlencode "version=1.0.0" "${DT_URL}/api/v1/project/lookup")
case $code in
  200) ;;
  404)
    dt PUT /api/v1/project -d "$(jq -n --arg n "$TENANT" '{name: $n, version: "1.0.0", classifier: "APPLICATION", active: true}')" >/dev/null
    echo "created parent project ${TENANT}"
    ;;
  *)
    echo "parent project lookup failed: HTTP ${code}" >&2
    exit 1
    ;;
esac

created=0
pending=0
deferred=0
while IFS=$'\t' read -r cluster digest artifact <&3; do
  found=$(dt GET "/api/v1/project/tag/$(urlenc "digest=${digest}")?pageSize=1&pageNumber=1" | jq length)
  if [ "$found" -gt 0 ]; then
    continue
  fi
  scan="runtime-${digest:7:20}"
  if kubectl -n "$NAMESPACE" get "scans.${scan_group}" "$scan" >/dev/null 2>&1; then
    pending=$((pending + 1))
    continue
  fi
  if [ "$created" -ge "$MAX_NEW_SCANS" ]; then
    deferred=$((deferred + 1))
    continue
  fi
  kubectl -n "$NAMESPACE" create -f - <<EOF
apiVersion: ${scan_gv}
kind: Scan
metadata:
  name: ${scan}
  labels:
    app.kubernetes.io/managed-by: image-inventory
  annotations:
    ${scan_group}/tenant: ${TENANT}
    image-inventory/first-seen-cluster: ${cluster}
spec:
  artifacts:
    - ${artifact}
EOF
  created=$((created + 1))
done 3<"$work/unique.tsv"
echo "scans created: ${created}, still pending: ${pending}, deferred to next run: ${deferred}"

if [ "$complete" != true ] || [ ! -s "$work/digests.txt" ]; then
  echo "skipping retirement: not every cluster answered"
  exit 0
fi

: >"$work/projects.tsv"
page=1
while :; do
  batch=$(dt GET "/api/v1/project/tag/$(urlenc "tenant=${TENANT}")?pageSize=100&pageNumber=${page}")
  n=$(jq length <<<"$batch")
  if [ "$n" -eq 0 ]; then
    break
  fi
  jq -r '.[] | [.uuid, .version, (if .active == false then "false" else "true" end)] | @tsv' <<<"$batch" >>"$work/projects.tsv"
  if [ "$n" -lt 100 ]; then
    break
  fi
  page=$((page + 1))
done

deactivated=0
reactivated=0
while IFS=$'\t' read -r uuid version active <&3; do
  if grep -qxF "$version" "$work/digests.txt"; then
    if [ "$active" = false ]; then
      dt PATCH "/api/v1/project/${uuid}" -d '{"active": true}' >/dev/null
      reactivated=$((reactivated + 1))
    fi
  elif [ "$active" = true ]; then
    dt PATCH "/api/v1/project/${uuid}" -d '{"active": false}' >/dev/null
    deactivated=$((deactivated + 1))
  fi
done 3<"$work/projects.tsv"
echo "projects deactivated: ${deactivated}, reactivated: ${reactivated}"
