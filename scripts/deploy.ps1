# Suraksha one-command deploy (Windows PowerShell).
# Prerequisites: Docker running, AWS CLI v2 credentials, the AWS CDK CLI on PATH (npm i -g aws-cdk),
# and the virtual environments in suraksha\.venv and infra\.venv (see README.md).
#
#   .\scripts\deploy.ps1 -WebOrigin https://main.xxxxx.amplifyapp.com -SeedPassword "<family password>"
#   .\scripts\deploy.ps1 -WebOrigin https://... -ExtraContext "escalationContactTimeout=60","investigationWindowMin=2"
param(
  [Parameter(Mandatory = $true)][string]$WebOrigin,
  [string]$Region = "us-east-1",
  [string]$SeedPassword = "",
  [string[]]$ExtraContext = @()
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$env:AWS_REGION = $Region
$env:CDK_DEFAULT_REGION = $Region
$env:CDK_DEFAULT_ACCOUNT = (aws sts get-caller-identity --query Account --output text)
$stack = "AllyStack" # the deployed stack id; renaming it would create a second stack and API URL

Write-Host "== 1/5 tests"
Push-Location "$root\suraksha"
& .\.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "tests failed" }

Write-Host "== 2/5 secrets (AWS Secrets Manager: suraksha/runtime)"
& .\.venv\Scripts\python.exe scripts\put_secrets.py
if ($LASTEXITCODE -ne 0) { throw "writing secrets failed" }
Pop-Location

Write-Host "== 3/5 cdk deploy"
Push-Location "$root\infra"
& .\.venv\Scripts\Activate.ps1
$context = @("-c", "webOrigins=http://localhost:3000,$WebOrigin")
foreach ($item in $ExtraContext) { $context += @("-c", $item) }
cdk deploy $stack --require-approval never @context --outputs-file cdk-outputs.json
if ($LASTEXITCODE -ne 0) { throw "cdk deploy failed" }
$out = (Get-Content cdk-outputs.json -Raw | ConvertFrom-Json).$stack
deactivate
Pop-Location

Write-Host "== 4/5 seed the parent and family"
Push-Location "$root\suraksha"
$env:SURAKSHA_TABLE = $out.TableName
$env:COGNITO_USER_POOL_ID = $out.UserPoolId
if ($SeedPassword) {
  & .\.venv\Scripts\python.exe scripts\seed.py --cognito --password $SeedPassword
} else {
  & .\.venv\Scripts\python.exe scripts\seed.py
}
if ($LASTEXITCODE -ne 0) { throw "seeding failed" }
Pop-Location

Write-Host "== 5/5 frontend settings (set these as Amplify environment variables)"
Write-Host "NEXT_PUBLIC_SURAKSHA_API_URL=$($out.ApiUrl)"
Write-Host "NEXT_PUBLIC_COGNITO_USER_POOL_ID=$($out.UserPoolId)"
Write-Host "NEXT_PUBLIC_COGNITO_CLIENT_ID=$($out.UserPoolClientId)"
Write-Host "Twilio webhooks (Messaging and Voice): $($out.ApiUrl)/suraksha/twilio/inbound"
Write-Host "Subscribe to operational alarms: aws sns subscribe --topic-arn $($out.OpsTopicArn) --protocol email --notification-endpoint <you@example.org>"
