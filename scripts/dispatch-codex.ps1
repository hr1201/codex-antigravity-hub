<#
.SYNOPSIS
  Safe Windows PowerShell 5.1 dispatcher for Codex CLI (Track A Dev / Blind Review / Final Gate).
.EXAMPLE
  .\scripts\dispatch-codex.ps1 -Workspace . -Mode final_gate -Effort xhigh -IncludeGlobs "server/**/*.py,web/src/**/*.tsx" -Screenshots "docs/images/workflow-atlas.png"
#>
param(
  [string]$Workspace = ".",
  [ValidateSet("blind_review", "track_dev", "final_gate")]
  [string]$Mode = "final_gate",
  [string]$Model = "gpt-6.3-astra",
  [ValidateSet("medium", "high", "xhigh")]
  [string]$Effort = "xhigh",
  [string]$Prompt = "Perform a strict audit for P0/P1 blockers. End with P0_COUNT, P1_COUNT, and GATE_VERDICT: PASS|FAIL.",
  [string]$IncludeGlobs = "server/**/*.py,web/src/**/*.ts,web/src/**/*.tsx",
  [string[]]$Screenshots = @(),
  [string]$OutReport = ""
)

$ErrorActionPreference = "Stop"
$OutputEncoding = [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$ws = (Resolve-Path -LiteralPath $Workspace).Path
if ($ws.Length -gt 3) { $ws = $ws.TrimEnd('\', '/') }

$cx = if ($env:CODEX_BIN -and (Test-Path -LiteralPath $env:CODEX_BIN)) { $env:CODEX_BIN } else { $null }
if (-not $cx) { $cx = (Get-Command codex -ErrorAction SilentlyContinue).Source }
if (-not $cx) {
  $alias = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\codex.exe"
  if (Test-Path -LiteralPath $alias) { $cx = $alias }
}
if (-not $cx) {
  $pkgLoc = (Get-AppxPackage -Name 'OpenAI.Codex' -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty InstallLocation)
  if ($pkgLoc) {
    $cand = Join-Path $pkgLoc "app\resources\codex.exe"
    if (Test-Path -LiteralPath $cand) { $cx = $cand }
  }
}
if (-not $cx) {
  $cx = (Get-ChildItem "C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe" -ErrorAction SilentlyContinue | Select-Object -Last 1).FullName
}
if (-not $cx) { throw "codex CLI not found in CODEX_BIN, PATH, or WindowsApps." }

if (-not $OutReport) {
  $OutReport = Join-Path $env:TEMP ("codex_hub_" + $Mode + "_report.md")
}

$stdinFile = Join-Path $env:TEMP ("codex_hub_stdin_" + [guid]::NewGuid().ToString("N") + ".txt")
$headerFile = Join-Path $env:TEMP ("codex_hub_hdr_" + [guid]::NewGuid().ToString("N") + ".txt")
try {
  [System.IO.File]::WriteAllText($headerFile, $Prompt, (New-Object System.Text.UTF8Encoding($false)))
  if ($Mode -eq "track_dev") {
    Copy-Item -LiteralPath $headerFile -Destination $stdinFile -Force
  } else {
    $bundler = Join-Path $PSScriptRoot "bundle_gate.py"
    python $bundler --workspace $ws --out $stdinFile --include $IncludeGlobs --header-file $headerFile
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  }

  $argsList = @("exec", "--skip-git-repo-check", "-C", $ws, "-m", $Model, "--effort", $Effort)
  if ($Mode -eq "track_dev") {
    $argsList += "--approve-for-me"
  } else {
    $argsList += @("-s", "read-only", "--no-subagents")
  }
  foreach ($img in $Screenshots) {
    if ($img) {
      $fullImg = if ([System.IO.Path]::IsPathRooted($img)) { $img } else { Join-Path $ws $img }
      $argsList += @("-i", $fullImg)
    }
  }
  $argsList += @("-o", $OutReport, "-")

  Get-Content -LiteralPath $stdinFile -Raw -Encoding UTF8 | & $cx @argsList
  $ec = $LASTEXITCODE
  if (Test-Path -LiteralPath $OutReport) {
    Get-Content -LiteralPath $OutReport -Raw -Encoding UTF8
  }
  exit $ec
} finally {
  Remove-Item -LiteralPath $stdinFile -Force -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $headerFile -Force -ErrorAction SilentlyContinue
}
