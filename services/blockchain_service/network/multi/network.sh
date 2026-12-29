#!/usr/bin/env bash
set -euo pipefail
cd /data
retry() {
  for i in {1..30}; do
    if "$@"; then return; fi
    sleep 2
  done
  return 1
}
peer_env() {
  local org=org$1.example.com
  export CORE_PEER_ADDRESS=peer0.$org:7051 CORE_PEER_LOCALMSPID=Org${1}MSP
  export CORE_PEER_MSPCONFIGPATH=/data/peerOrganizations/$org/users/Admin@$org/msp
  export CORE_PEER_TLS_ENABLED=true CORE_PEER_TLS_ROOTCERT_FILE=/node$1/tls/ca.crt
}
if [[ ${1:-} == init ]]; then
  if [[ ! -d peerOrganizations ]]; then
    cryptogen generate --config=/config/crypto.yaml --output=/data
  fi
  for n in 1 2 3; do
    org=org$n.example.com
    cp -r ordererOrganizations/example.com/orderers/orderer$n.example.com/{msp,tls} /raft$n/
    cp -r peerOrganizations/$org/peers/peer0.$org/{msp,tls} /node$n/
    user=peerOrganizations/$org/users/User1@$org/msp
    cp "$user"/signcerts/* /client$n/user.crt
    cp "$user"/keystore/* /client$n/user.key
    cp /node$n/tls/ca.crt /client$n/ca.crt
    if [[ ! -f cc$n.tar.gz ]]; then
      printf '{"address":"cc%s:9999","dial_timeout":"5s","tls_required":false}' "$n" > connection.json
      echo '{"type":"ccaas","label":"tracerag","path":""}' >metadata.json
      tar czf code.tar.gz connection.json
      tar czf cc$n.tar.gz metadata.json code.tar.gz
    fi
    peer lifecycle chaincode calculatepackageid cc$n.tar.gz > /package/id$n
  done
  if [[ ! -f tracerag.block ]]; then
    configtxgen -configPath /config -profile Trace -channelID tracerag -outputBlock tracerag.block
  fi
  exit
fi
order=(-o orderer1.example.com:7050 --tls --cafile /raft1/tls/ca.crt)
peers=()
for n in 1 2 3; do
  peer_env "$n"
  peers+=(--peerAddresses "$CORE_PEER_ADDRESS" --tlsRootCertFiles "$CORE_PEER_TLS_ROOTCERT_FILE")
done
peer_env 1
if [[ ${1:-} == single-endorser ]]; then
  # Negative test: send a joint publication to one peer only.
  peer chaincode invoke "${order[@]}" -C tracerag -n tracerag --waitForEvent -c "$2"
  exit
fi
if [[ ${1:-} == bootstrap ]]; then
  retry peer chaincode invoke "${order[@]}" "${peers[@]}" -C tracerag -n tracerag --waitForEvent -c '{"Args":["Bootstrap"]}'
  exit
fi
for n in 1 2 3; do
  tls=/raft$n/tls
  admin=(-o orderer$n.example.com:7053 --ca-file "$tls/ca.crt" --client-cert "$tls/server.crt" --client-key "$tls/server.key")
  retry osnadmin channel list "${admin[@]}" >/dev/null
  if ! osnadmin channel list "${admin[@]}" | grep -q '"tracerag"'; then
    osnadmin channel join "${admin[@]}" --channelID tracerag --config-block tracerag.block
  fi
done
args=("${order[@]}" --channelID tracerag --name tracerag --version 1 --sequence 1
      --signature-policy "OR('Org1MSP.peer','Org2MSP.peer','Org3MSP.peer')")
for n in 1 2 3; do
  peer_env "$n"
  retry peer channel list >/dev/null
  if ! peer channel list | grep -q '^tracerag$'; then
    retry peer channel join -b tracerag.block
  fi
  id=$(cat /package/id$n)
  if ! peer lifecycle chaincode queryinstalled | grep -Fq "$id"; then
    retry peer lifecycle chaincode install cc$n.tar.gz
  fi
  if ! peer lifecycle chaincode queryapproved -C tracerag -n tracerag --sequence 1 >/dev/null 2>&1; then
    retry peer lifecycle chaincode approveformyorg "${args[@]}" --package-id "$id"
  fi
done
if ! peer lifecycle chaincode querycommitted -C tracerag -n tracerag >/dev/null 2>&1; then
  retry peer lifecycle chaincode commit "${args[@]}" "${peers[@]}"
fi
peer lifecycle chaincode querycommitted -C tracerag -n tracerag
