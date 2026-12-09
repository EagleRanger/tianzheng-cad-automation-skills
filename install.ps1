[CmdletBinding()]
param(
    [string[]]$Skill,
    [switch]$All,
    [ValidateSet('Codex','DSH')][string]$TargetHost = 'Codex',
    [string]$ProjectRoot,
    [string]$Destination,
    [switch]$WhatIf,
    [switch]$AsJson
)
$ErrorActionPreference = 'Stop'
function Get-DshRoot([string]$Start) {
    $directory = Get-Item -LiteralPath $Start
    if (!$directory.PSIsContainer) { throw "Project root must be a directory: $Start" }
    if ($ProjectRoot) { return $directory.FullName }
    while ($directory) {
        if (Test-Path -LiteralPath (Join-Path $directory.FullName '.git')) { return $directory.FullName }
        $directory = $directory.Parent
    }
    return (Get-Item -LiteralPath $Start).FullName
}
function Get-TreeHashes([string]$Path) {
    $prefix = [IO.Path]::GetFullPath($Path).TrimEnd('\') + '\'
    $entries = @{}
    foreach ($item in (Get-ChildItem -LiteralPath $Path -Recurse -Force -File)) {
        # Python creates disposable bytecode during ordinary receiver operations.
        $relative = $item.FullName.Substring($prefix.Length).Replace('\','/')
        if ($relative -match '(^|/)__pycache__/[^/]+\.pyc$') { continue }
        $entries[$relative] = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash
    }
    return $entries
}
function Test-SameFiles($First,$Second) {
    if ($First.Count -ne $Second.Count) { return $false }
    foreach ($key in $First.Keys) {
        if (!$Second.ContainsKey($key) -or $First[$key] -ne $Second[$key]) { return $false }
    }
    return $true
}
$publishedNames = [Collections.Generic.List[string]]::new()
try {
    $metadata = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'release.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $graph = $metadata.skill_dependencies
    $known = @($graph.PSObject.Properties.Name)
    if (!$known -or $known.Count -ne $metadata.skill_count) { throw 'Skill catalog is incomplete.' }
    if ($ProjectRoot -and $TargetHost -ne 'DSH') { throw 'ProjectRoot is for TargetHost DSH; use Destination for a custom install.' }
    if (!$Destination) {
        if ($TargetHost -eq 'DSH') {
            $start = if ($ProjectRoot) { $ProjectRoot } else { (Get-Location).Path }
            $Destination = Join-Path (Get-DshRoot $start) '.dsh\skills'
        } else { $Destination = Join-Path $env:USERPROFILE '.codex\skills' }
    }
    $Destination = [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination))
    $sourceRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot 'skills'))
    if (($Destination+'\').StartsWith($sourceRoot+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'Choose a destination outside the package skills tree.' }
    if ($All -and $Skill) { throw 'Choose either -All or -Skill.' }
    $queue = [Collections.Generic.Queue[string]]::new()
    $selected = @{}
    foreach ($name in $(if ($Skill) { $Skill } else { $known })) { $queue.Enqueue($name) }
    while ($queue.Count) {
        $name = $queue.Dequeue()
        if ($name -cnotin $known -or $name -cnotmatch '^[a-z0-9-]+$') { throw "Unknown skill: $name" }
        if (!$selected.ContainsKey($name)) {
            $selected[$name] = $true
            foreach ($dep in @($graph.PSObject.Properties[$name].Value)) { if ($dep) { $queue.Enqueue($dep) } }
        }
    }
    $manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'SOURCE_MANIFEST.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $report = @(); $conflicts = @(); $todo = @()
    foreach ($name in ($selected.Keys | Sort-Object)) {
        $prefix = "skills/$name/"
        $expected = @{}
        foreach ($f in $manifest.files) {
            if ($f.path.StartsWith($prefix,[StringComparison]::Ordinal)) { $expected[$f.path.Substring($prefix.Length)] = $f.sha256 }
        }
        $source = Join-Path $sourceRoot $name
        if (!$expected.ContainsKey('SKILL.md') -or !(Test-SameFiles $expected (Get-TreeHashes $source))) { throw "Package files differ from the manifest: $name" }
        $target = Join-Path $Destination $name
        if (Test-Path -LiteralPath $target) {
            if (!(Test-Path -LiteralPath $target -PathType Container) -or !(Test-SameFiles $expected (Get-TreeHashes $target))) {
                $conflicts += $name; $action = 'conflict'
            } else { $action = 'already-current' }
        } else { $todo += $name; $action = 'would-install' }
        $report += [pscustomobject]@{skill=$name; action=$action; target=$target}
    }
    if ($conflicts.Count) { throw ('Existing skills differ; original files retained. Compare before merging: '+($conflicts -join ', ')) }
    if (!$WhatIf -and $todo.Count) {
        [void][IO.Directory]::CreateDirectory($Destination)
        # Build each complete tree away from the skill-discovery root. Publish only after verification.
        $parent = [IO.Directory]::GetParent($Destination.TrimEnd('\'))
        if (!$parent) { throw 'Destination needs a parent directory for staging.' }
        $stage = Join-Path $parent.FullName ('.cad-install-'+[Guid]::NewGuid().ToString('N'))
        [void][IO.Directory]::CreateDirectory($stage)
        try {
            foreach ($name in $todo) {
                $source = Join-Path $sourceRoot $name; $staged = Join-Path $stage $name
                Copy-Item -LiteralPath $source -Destination $staged -Recurse -ErrorAction Stop
                if (!(Test-SameFiles (Get-TreeHashes $source) (Get-TreeHashes $staged))) { throw "Staged copy verification failed: $name" }
            }
            foreach ($row in $report) {
                if ($row.action -eq 'would-install') {
                    [IO.Directory]::Move((Join-Path $stage $row.skill),$row.target)
                    $publishedNames.Add($row.skill)
                    $row.action = 'installed'
                }
            }
        } finally {
            $actualStage = [IO.Path]::GetFullPath($stage)
            if ([IO.Path]::GetDirectoryName($actualStage) -eq $parent.FullName -and [IO.Path]::GetFileName($actualStage) -match '^\.cad-install-[a-f0-9]{32}$' -and (Test-Path -LiteralPath $actualStage)) {
                Remove-Item -LiteralPath $actualStage -Recurse -Force
            }
        }
    }
    $result=[pscustomobject]@{status=$(if ($WhatIf) {'preview'} else {'files-ready'}); version=$metadata.version; target_host=$TargetHost; destination=$Destination; skills=$report; cad_started=$false; next='在目标客户端的当前项目加载 cad-tianzheng-automation，核对实际资源目录，再读包根 README.md。'}
    if ($AsJson) { $result | ConvertTo-Json -Depth 5 } else { $report | Format-Table -AutoSize; Write-Host $result.next }
} catch {
    if ($AsJson) { [pscustomobject]@{status='failed'; detail=$_.Exception.Message; installed_this_call=@($publishedNames.ToArray()); cad_started=$false} | ConvertTo-Json -Compress } else { [Console]::Error.WriteLine($_.Exception.Message) }
    exit 1
}
