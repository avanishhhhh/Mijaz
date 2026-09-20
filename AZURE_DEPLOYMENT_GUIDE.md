# Azure Deployment Guide for Mizaaj (PMIS 2.0)

This guide walks you through deploying Mizaaj to Microsoft Azure using your **Azure for Students** credits.

---

## 🏗 Architecture Summary

- **Frontend**: Azure Static Web Apps (Next.js) or Azure Container Apps
- **Backend**: Azure Container Apps (FastAPI + Python 3.11 + FFmpeg)
- **Persistent Storage**: Azure Files Share (mounted to `/app/data` to retain `metadata.db` & `chroma_db`)

---

## 🚀 Option A: Deploy via Azure Portal (GUI)

### 1. Create a Resource Group
1. Go to [portal.azure.com](https://portal.azure.com).
2. Search for **Resource groups** $\rightarrow$ Click **+ Create**.
3. Name: `rg-mizaj`
4. Region: Choose the closest region to you (e.g. `Central India` or `East US`).
5. Click **Review + Create**.

---

### 2. Create Storage Account for Persistent SQLite & ChromaDB
1. In Azure Portal, search for **Storage accounts** $\rightarrow$ Click **+ Create**.
2. Settings:
   - Resource Group: `rg-mizaj`
   - Storage account name: `stamizajdata` (must be globally unique and lowercase)
   - Performance: **Standard**
   - Redundancy: **Locally-redundant storage (LRS)** (cheapest for personal projects)
3. Click **Review + Create**.
4. Once created, go to the storage resource $\rightarrow$ Click **File shares** (left menu) $\rightarrow$ **+ File share**.
5. Name it `mizaj-data` and click **Create**.

---

### 3. Deploy the Backend to Azure Container Apps
1. In Azure Portal, search for **Container Apps** $\rightarrow$ Click **+ Create**.
2. Basics:
   - Resource Group: `rg-mizaj`
   - Container App Name: `mizaj-api`
   - Region: Same as resource group
   - Container Apps Environment: Create new (e.g. `env-mizaj`)
3. App Settings:
   - Target Port: `8000`
   - Ingress: Enabled (Accept traffic from anywhere)
4. Storage Mount:
   - In the Container App Environment, link your `stamizajdata` Azure File Share and mount it to path `/app/data`.
5. Environment Variables / Secrets:
   Add your keys:
   - `GROQ_API_KEY`
   - `OPENAI_API_KEY`
   - `YOUTUBE_API_KEY`
   - `YOUTUBE_CLIENT_ID`
   - `YOUTUBE_CLIENT_SECRET`
   - `PRIMARY_LLM_PROVIDER=groq`
   - `GROQ_MODEL=llama-3.3-70b-versatile`

---

### 4. Deploy Frontend (Next.js) via Azure Static Web Apps
1. In Azure Portal, search for **Static Web Apps** $\rightarrow$ Click **+ Create**.
2. Basics:
   - Resource Group: `rg-mizaj`
   - Name: `mizaj-web`
   - Plan: **Free** (Included free in Azure)
   - Source: **GitHub** $\rightarrow$ Authorize and select your Mizaaj repository.
3. Build Details:
   - Build Presets: **Next.js**
   - App location: `/frontend`
   - Output location: `.next`
4. In Environment variables for Static Web Apps:
   - `NEXT_PUBLIC_API_URL`: Set to your backend's Container App URL (e.g., `https://mizaj-api.azurecontainerapps.io`).

---

## ⚡ Option B: Deploy via Azure CLI (Fastest)

If you have Azure CLI installed or use Azure Cloud Shell (the `>_` icon at the top of Azure Portal):

```bash
# 1. Login & set variables
az login
RG="rg-mizaj"
LOCATION="centralindia"
STORAGE_ACCOUNT="stamizajdata$RANDOM"
CONTAINER_ENV="env-mizaj"
API_APP_NAME="mizaj-api"

# 2. Create Resource Group
az group create --name $RG --location $LOCATION

# 3. Create Storage Account & File Share
az storage account create --name $STORAGE_ACCOUNT --resource-group $RG --location $LOCATION --sku Standard_LRS
STORAGE_KEY=$(az storage account keys list --resource-group $RG --account-name $STORAGE_ACCOUNT --query "[0].value" --output tsv)
az storage share create --name "mizaj-data" --account-name $STORAGE_ACCOUNT --account-key $STORAGE_KEY

# 4. Create Container App Environment
az containerapp env create --name $CONTAINER_ENV --resource-group $RG --location $LOCATION

# 5. Link File Share Storage to Container Environment
az containerapp env storage set \
  --name $CONTAINER_ENV \
  --resource-group $RG \
  --storage-name "mizajstorage" \
  --azure-file-account-name $STORAGE_ACCOUNT \
  --azure-file-account-key $STORAGE_KEY \
  --azure-file-share-name "mizaj-data" \
  --access-mode "ReadWrite"
```
