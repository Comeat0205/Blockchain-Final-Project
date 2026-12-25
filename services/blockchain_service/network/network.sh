#!/usr/bin/env bash
set -euo pipefail
cd /data
if [[ ${1:-} == init ]]; then
  if [[ ! -d peerOrganizations ]]; then
    cryptogen generate --config=/config/crypto.yaml --output=/data
  fi
  if [[ ! -f tracerag.block ]]; then
    configtxgen -configPath /config -profile Trace -channelID tracerag -outputBlock tracerag.block
  fi
  exit 0
fi
retry() {
  for i in {1..15}; do
    if "$@"; then return 0; fi
    sleep 2
  done
  return 1
}
tls=/data/ordererOrganizations/example.com/orderers/orderer.example.com/tls
admin=(-o orderer.example.com:7053 --ca-file "$tls/ca.crt" --client-cert "$tls/server.crt" --client-key "$tls/server.key")
if ! osnadmin channel list "${admin[@]}" | grep -q '"tracerag"'; then
  retry osnadmin channel join "${admin[@]}" --channelID tracerag --config-block tracerag.block
fi
if ! peer channel list | grep -q '^tracerag$'; then
  retry peer channel join -b tracerag.block
fi
if [[ ! -f cc.tar.gz ]]; then
  echo '{"address":"chaincode:9999","dial_timeout":"10s","tls_required":false}' > connection.json
  echo '{"type":"ccaas","label":"tracerag","path":""}' > metadata.json
  tar czf code.tar.gz connection.json
  tar czf cc.tar.gz metadata.json code.tar.gz
fi
id=$(peer lifecycle chaincode calculatepackageid cc.tar.gz)
echo "$id" >/package/id
if ! peer lifecycle chaincode queryinstalled | grep -Fq "$id"; then
  retry peer lifecycle chaincode install cc.tar.gz
fi
user=/data/peerOrganizations/org1.example.com/users/User1@org1.example.com/msp
cp "$user"/signcerts/* /client/user.crt
cp "$user"/keystore/* /client/user.key
cp "$CORE_PEER_TLS_ROOTCERT_FILE" /client/ca.crt
args=(-o orderer.example.com:7050 --tls --cafile "$tls/ca.crt" --channelID tracerag --name tracerag --version 1 --sequence 1)
if ! peer lifecycle chaincode querycommitted -C tracerag -n tracerag >/dev/null 2>&1; then
  if ! peer lifecycle chaincode queryapproved -C tracerag -n tracerag --sequence 1 >/dev/null 2>&1; then
    retry peer lifecycle chaincode approveformyorg "${args[@]}" --package-id "$id"
  fi
  retry peer lifecycle chaincode commit "${args[@]}" --peerAddresses "$CORE_PEER_ADDRESS" --tlsRootCertFiles "$CORE_PEER_TLS_ROOTCERT_FILE"
fi
peer lifecycle chaincode querycommitted -C tracerag -n tracerag
