<#
.SYNOPSIS
  Safe Windows PowerShell 5.1 dispatcher for Codex CLI (Track A Dev / Blind Review / Final Gate).
.EXAMPLE
  .\scripts\dispatch-codex.ps1 -Workspace . -Mode final_gate -Effort xhigh -IncludeGlobs "server/**/*.py,web/src/**/*.tsx" -Screenshots "docs/images/workflow-atlas.png"
.EXAMPLE
  .\scripts\dispatch-codex.ps1 -Workspace . -Mode track_dev -Effort high -Prompt "Implement feature X under web/src/**"
#>
param(
  [string]$Workspace = ".",
  [ValidateSet("blind_review", "track_dev", "final_gate")]
  [string]$Mode = "final_gate",
  [string]$Model = "gpt-6.3-astra",
  [ValidateSet("medium", "high", "xhigh")]
  [string]$Effort = "xhigh",
  [string]$Prompt = "",
  [string]$PromptFile = "",
  [string]$IncludeGlobs = "server/**/*.py,scripts/**,web/src/**/*.ts,web/src/**/*.tsx,web/src/**/*.mjs,.github/workflows/*.yml",
  [string[]]$Screenshots = @(),
  [string]$OutReport = "",
  [string]$GitRef = ""
)

$ErrorActionPreference = "Stop"
[Console]::InputEncoding = [Console]::OutputEncoding = $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$ws = (Resolve-Path -LiteralPath $Workspace).Path
if ($ws.Length -gt 3) { $ws = $ws.TrimEnd('\', '/') }

$py = if ($env:PYTHON -and (Test-Path -LiteralPath $env:PYTHON)) { $env:PYTHON } else { "python" }
$verifier = Join-Path $PSScriptRoot "verify_gate.py"
$bundler = Join-Path $PSScriptRoot "bundle_gate.py"

$cx = if ($env:CODEX_BIN -and (Test-Path -LiteralPath $env:CODEX_BIN)) { (Resolve-Path -LiteralPath $env:CODEX_BIN).Path } else { $null }
if (-not $cx) {
  # R10-P1-05 & R11-P1-05: Respect PATH directory precedence! Prefer directly executable binaries (.exe/.cmd/.bat)
  # inside the FIRST matching PATH directory without skipping past a prepended codex.ps1 to a later directory!
  $cmds = @(Get-Command codex -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -and (Test-Path -LiteralPath $_.Source) })
  if ($cmds.Count -gt 0) {
    $firstDir = Split-Path -Parent $cmds[0].Source
    $sameDirApp = $cmds | Where-Object { (Split-Path -Parent $_.Source) -eq $firstDir -and $_.CommandType -eq "Application" -and $_.Source -match '\.(exe|cmd|bat|com)$' } | Select-Object -First 1
    if ($sameDirApp) {
      $cx = $sameDirApp.Source
    } else {
      $cand = $cmds[0].Source
      if ($cand -match '\.ps1$') {
        $sibExe = [System.IO.Path]::ChangeExtension($cand, ".exe")
        $sibCmd = [System.IO.Path]::ChangeExtension($cand, ".cmd")
        if (Test-Path -LiteralPath $sibExe) { $cx = $sibExe }
        elseif (Test-Path -LiteralPath $sibCmd) { $cx = $sibCmd }
        else { $cx = $cand }
      } else {
        $cx = $cand
      }
    }
  }
}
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

$runId = [guid]::NewGuid().ToString("N")
if (-not $OutReport) {
  $OutReport = Join-Path $env:TEMP ("codex_hub_" + $Mode + "_" + $runId.Substring(0, 8) + "_report.md")
}

# R6-P1-10, R8-P1-05 & R8-P1-09: Use a fresh private run dir for prompt normalization, UTF-8 screenshot validation, and private report!
$runTmpDir = Join-Path $env:TEMP ("codex_hub_" + $runId)
New-Item -ItemType Directory -Path $runTmpDir -Force | Out-Null
$stdinFile = Join-Path $runTmpDir "bundle.txt"
$headerFile = Join-Path $runTmpDir "header.txt"
$valOutFile = Join-Path $runTmpDir "validated_shots.txt"
$runLog = Join-Path $runTmpDir "codex.log"
$privateReport = Join-Path $runTmpDir "report.md"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
try {
  # P1-08 (R5), R7-P1-12 & R8-P1-09: Share exact verify_gate.py --check-prompt normalization (PS 5.1 safe, no PS 6+ `u{} escapes!)
  if ($PromptFile) {
    $resolvedPf = (Resolve-Path -LiteralPath $PromptFile).Path
    Copy-Item -LiteralPath $resolvedPf -Destination $headerFile -Force
  } else {
    [System.IO.File]::WriteAllText($headerFile, $Prompt, $utf8NoBom)
  }
  & $py $verifier --check-prompt $headerFile
  $promptRc = $LASTEXITCODE
  if ($promptRc -eq 0) {
    $effectivePrompt = [System.IO.File]::ReadAllText($headerFile, $utf8NoBom)
  } elseif ($promptRc -eq 3) {
    if ($Mode -eq "track_dev") {
      [Console]::Error.WriteLine("ERROR: -Mode track_dev requires an explicit development brief via -Prompt or -PromptFile.")
      exit 2
    } elseif ($Mode -eq "blind_review") {
      $effectivePrompt = "Perform a read-only architectural blind review of the design/code. Identify edge cases, race conditions, and missing invariants. Advisory only (non-gating)."
    } else {
      $effectivePrompt = "Perform a strict Final Code & Visual Gate audit for P0/P1 release blockers. End with exact contiguous footer lines:`nP0_COUNT: <int>`nP1_COUNT: <int>`nGATE_VERDICT: PASS|FAIL"
    }
    [System.IO.File]::WriteAllText($headerFile, $effectivePrompt, $utf8NoBom)
  } else {
    [Console]::Error.WriteLine("ERROR: Prompt validation failed (exit $promptRc).")
    exit 2
  }

  # P1-06 (R5), R7-P1-06 & R8-P1-05: Transport validated Unicode screenshot paths through a UTF-8 file (never ANSI stdout)!
  $resolvedShots = @()
  $cleanShots = @($Screenshots | Where-Object { $_ -and $_.Trim() })
  if ($cleanShots.Count -gt 0) {
    $valArgs = @($verifier, "--validate-images", "--workspace", $ws, "--out-file", $valOutFile)
    foreach ($img in $cleanShots) {
      $valArgs += @("--screenshot", $img)
    }
    & $py @valArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    if (-not (Test-Path -LiteralPath $valOutFile)) {
      [Console]::Error.WriteLine("ERROR: Validated screenshot list file was not created.")
      exit 2
    }
    $resolvedShots = @([System.IO.File]::ReadAllLines($valOutFile, $utf8NoBom) | Where-Object { $_ -and $_.Trim() })
    if ($resolvedShots.Count -ne $cleanShots.Count) {
      [Console]::Error.WriteLine("ERROR: Validated screenshot count ($($resolvedShots.Count)) did not match requested ($($cleanShots.Count)).")
      exit 2
    }
    foreach ($absImg in $resolvedShots) {
      if (-not (Test-Path -LiteralPath $absImg)) {
        [Console]::Error.WriteLine("ERROR: Validated screenshot path does not exist: $absImg")
        exit 2
      }
    }
    if ($Mode -eq "final_gate" -and $effectivePrompt -notmatch "VISUAL_GATE") {
      $effectivePrompt = $effectivePrompt + "`n`n[Visual Evidence Gate] Inspect all attached screenshots (-i) and confirm with an explicit line: VISUAL_GATE: PASS (or VISUAL_GATE: FAIL)."
      [System.IO.File]::WriteAllText($headerFile, $effectivePrompt, $utf8NoBom)
    }
  }

  if ($Mode -eq "track_dev") {
    Copy-Item -LiteralPath $headerFile -Destination $stdinFile -Force
  } else {
    $bundleArgs = @($bundler, "--workspace", $ws, "--out", $stdinFile, "--include", $IncludeGlobs, "--header-file", $headerFile)
    if ($GitRef -and $GitRef.Trim()) {
      $bundleArgs += @("--git-ref", $GitRef.Trim())
    }
    & $py @bundleArgs
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  }

  $argsList = @("exec", "--skip-git-repo-check", "-C", $ws, "-m", $Model, "--effort", $Effort)
  if ($Mode -eq "track_dev") {
    $argsList += "--approve-for-me"
  } else {
    $argsList += @("-s", "read-only", "--no-subagents")
  }
  foreach ($img in $resolvedShots) {
    $argsList += @("-i", $img)
  }
  $argsList += @("-o", $privateReport, "-")

  # R6-P1-09 & R9-P1-06: Preserve 100% raw unmodified stdout+stderr OS bytes directly to $runLog via verify_gate.py --exec-capture
  # (NEVER PowerShell string capture/re-encoding which replaces invalid bytes before strict verification!)
  & $py $verifier --exec-capture --stdin-file $stdinFile --log-file $runLog -- $cx @argsList
  $ec = $LASTEXITCODE

  if ($ec -ne 0) {
    if (Test-Path -LiteralPath $runLog) {
      $errPreview = [System.IO.File]::ReadAllText($runLog, (New-Object System.Text.UTF8Encoding($false, $false)))
      if ($errPreview) { [Console]::Error.WriteLine($errPreview) }
    }
    exit $ec
  }

  $verifyArgs = @($verifier, "--report", $privateReport, "--log-file", $runLog, "--stdin-file", $stdinFile, "--mode", $Mode, "--print-report")
  foreach ($img in $resolvedShots) {
    $verifyArgs += @("--screenshot", $img)
  }
  & $py @verifyArgs
  $verifyExit = $LASTEXITCODE

  if (Test-Path -LiteralPath $privateReport) {
    $outParent = Split-Path -Parent $OutReport
    if ($outParent -and -not (Test-Path -LiteralPath $outParent)) {
      New-Item -ItemType Directory -Path $outParent -Force | Out-Null
    }
    Copy-Item -LiteralPath $privateReport -Destination $OutReport -Force
  }
  exit $verifyExit
} finally {
  Remove-Item -LiteralPath $runTmpDir -Recurse -Force -ErrorAction SilentlyContinue
}
