#!/usr/bin/env bash
# Usage: source scripts/seed_password.sh   Puts the demo password of the Azure environment into SEED_PASSWORD without printing it.
export SEED_PASSWORD=$(az keyvault secret show --vault-name "kv-smarthosp-$(cat infra/.suffix)" -n seed-password --query value -o tsv | tr -d '\r')
export BASE_URL="https://shp-gateway.$(python -c "import json;print(json.load(open('infra/outputs.json'))['envDomain']['value'])" | tr -d '\r')"
