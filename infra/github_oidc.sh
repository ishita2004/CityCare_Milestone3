#!/usr/bin/env bash
# One-time setup of the passwordless trust between GitHub Actions and Azure. Usage: infra/github_oidc.sh <owner/repo> <resource group>
set -euo pipefail
REPO=$1; RG=$2
APP=$(az ad app create --display-name "smart-hospital-ci" --query appId -o tsv)
az ad sp create --id "$APP" -o none
az ad app federated-credential create --id "$APP" --parameters "{\"name\":\"main\",\"issuer\":\"https://token.actions.githubusercontent.com\",\"subject\":\"repo:$REPO:environment:demo\",\"audiences\":[\"api://AzureADTokenExchange\"]}" -o none
SCOPE=$(az group show -n "$RG" --query id -o tsv)
az role assignment create --assignee "$APP" --role Contributor --scope "$SCOPE" -o none
az role assignment create --assignee "$APP" --role "Role Based Access Control Administrator" --scope "$SCOPE" -o none
echo "Set these GitHub variables: AZURE_CLIENT_ID=$APP AZURE_TENANT_ID=$(az account show --query tenantId -o tsv) AZURE_SUBSCRIPTION_ID=$(az account show --query id -o tsv) RESOURCE_GROUP=$RG NAME_SUFFIX=$(cat infra/.suffix)"
