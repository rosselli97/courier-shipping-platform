# Deploy MUVPACK su Google Cloud Run (servizio unico: frontend + API).
#
# Uso tipico (dalla root del progetto):
#   .\deploy.ps1 -DatabaseUrl "postgresql://USER:PASS@HOST/DB?sslmode=require" -SecretKey "una-stringa-casuale-lunga"
#
# Prima volta: gcloud auth login; gcloud config set project 435957898960
# Poi mappa il dominio muvpack.it con:  .\deploy.ps1 -MapDomain
#
# Le variabili MUVPACK_DATABASE_URL / MUVPACK_SECRET_KEY vengono salvate sul
# servizio Cloud Run. In alternativa usa Secret Manager (consigliato in produzione).

param(
    [string]$ProjectId = "435957898960",
    [string]$Region = "europe-west1",
    [string]$Service = "muvpack",
    [string]$Repo = "muvpack",
    [string]$DatabaseUrl = $env:MUVPACK_DATABASE_URL,
    [string]$SecretKey = $env:MUVPACK_SECRET_KEY,
    [switch]$MapDomain
)

$ErrorActionPreference = "Stop"

function Invoke-Gcloud {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Args)
    & gcloud @Args
    if ($LASTEXITCODE -ne 0) { throw "gcloud $($Args -join ' ') non riuscito (exit $LASTEXITCODE)" }
}

Write-Host "Progetto: $ProjectId | Regione: $Region | Servizio: $Service"
Invoke-Gcloud config set project $ProjectId | Out-Null

# 1. Artifact Registry (creato solo se manca)
& gcloud artifacts repositories describe $Repo --location $Region --format "value(name)" 2>$null | Out-Null
$repoExists = ($LASTEXITCODE -eq 0)
if (-not $repoExists) {
    Write-Host "Creo il repository Artifact Registry '$Repo'..."
    Invoke-Gcloud artifacts repositories create $Repo --repository-format docker --location $Region --description "MUVPACK container images"
}

# 2. Build + push dell'immagine
$image = "$Region-docker.pkg.dev/$ProjectId/$Repo/${Service}:latest"
Write-Host "Build immagine: $image"
Invoke-Gcloud builds submit --tag $image $PSScriptRoot

# 3. Deploy su Cloud Run
$envVars = @(
    "PUBLIC_BASE_URL=https://muvpack.it",
    "MUVPACK_COOKIE_SECURE=1",
    "MUVPACK_SESSION_SAMESITE=lax"
)
if ($DatabaseUrl) { $envVars += "MUVPACK_DATABASE_URL=$DatabaseUrl" } else { Write-Warning "MUVPACK_DATABASE_URL non impostata: passala con -DatabaseUrl o variabile d'ambiente." }
if ($SecretKey) { $envVars += "MUVPACK_SECRET_KEY=$SecretKey" } else { Write-Warning "MUVPACK_SECRET_KEY non impostata: passala con -SecretKey o variabile d'ambiente." }

Write-Host "Deploy su Cloud Run..."
Invoke-Gcloud run deploy $Service --image $image --region $Region --platform managed --allow-unauthenticated --port 8080 --update-env-vars ($envVars -join ",")

# 4. (Opzionale) Mappatura del dominio personalizzato su Cloud Run.
# La prima volta Google richiede la verifica della proprieta' del dominio
# (apre il browser su Search Console): gcloud domains verify muvpack.it
if ($MapDomain) {
    foreach ($domain in @("muvpack.it", "www.muvpack.it")) {
        Write-Host "Mappo il dominio $domain..."
        Invoke-Gcloud beta run domain-mappings create --service $Service --domain $domain --region $Region 2>$null
        Write-Host "Record DNS da inserire nel registrar per ${domain}:"
        Invoke-Gcloud beta run domain-mappings describe --domain $domain --region $Region --format "yaml(status.resourceRecords)"
    }
    Write-Host "Crea i record DNS qui sopra nel pannello del registrar (sezione DNS / Gestione DNS)."
    Write-Host "Per muvpack.it usa @ (apex), per www usa 'www'. Il certificato HTTPS si attiva in ~15 minuti."
}

Write-Host "Fatto. URL servizio:"
Invoke-Gcloud run services describe $Service --region $Region --format "value(status.url)"
