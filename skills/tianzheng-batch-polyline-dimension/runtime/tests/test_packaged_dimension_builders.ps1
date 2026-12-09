$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
$scripts = Join-Path $root 'scripts'
$scratch = Join-Path $root ('offline-build-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($scratch)
try {
    $check = & (Join-Path $scripts 'Invoke-PortableCadTest.ps1') -Stage Check
    if ($check.status -cne 'PASS' -or $check.cad_started -or $check.runtime_validated) {
        throw 'PORTABLE_CHECK_RESULT_MISMATCH'
    }
    $bundlePath = Join-Path $scratch 'portable-v12.lsp'
    $bundle = & (Join-Path $scripts 'build_continuous_selection_bundle_v12.ps1') `
        -OutputPath $bundlePath -Group ROAD -Offset 2.5
    $lisp = Get-Content -LiteralPath $bundlePath -Raw -Encoding UTF8
    $nativeFunction = $check.native_dependency.lisp_function
    $auditSource = Get-Content -LiteralPath (Join-Path $root 'src/CodexNativeGenerationPlacementAuditV2.cs') -Raw -Encoding UTF8
    if ($bundle.status -cne 'PASS' -or -not $lisp.Contains("'$nativeFunction") -or
        -not $auditSource.Contains(('[LispFunction("{0}")]' -f $nativeFunction))) {
        throw 'PORTABLE_BUNDLE_MANAGED_DEPENDENCY_MISMATCH'
    }

    $arc = @{ source_handle='A1'; segment_type='ARC'; segment_index=0; offset=2.5; group='SHORE' }
    $line = @{ source_handle='B2'; segment_type='LINE'; segment_index=1; offset=-1.25; group='ROAD' }
    $spec = @{
        schema_version=1
        expected_drawing=(Join-Path $scratch 'synthetic.dwg')
        summary_path=(Join-Path $scratch 'summary.tsv')
        details_path=(Join-Path $scratch 'details.tsv')
        stage_trace_path=(Join-Path $scratch 'trace.tsv')
        tasks=@($arc)
    }
    $specPath = Join-Path $scratch 'spec.json'
    $spec | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $specPath -Encoding utf8
    $targetedPath = Join-Path $scratch 'targeted-v40.lsp'
    $targeted = & (Join-Path $scripts 'build_targeted_confirm_arc_dimension_positive_v40.ps1') `
        -OutputPath $targetedPath -TaskSpecPath $specPath
    if ($targeted.status -cne 'PASS' -or $targeted.semantic_audit -cne 'PASS_V40') {
        throw 'PACKAGED_TARGETED_V40_BUILD_FAILED'
    }

    $spec.tasks = @($arc,$line)
    $spec | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $specPath -Encoding utf8
    $fullPath = Join-Path $scratch 'full-scope-v21.lsp'
    $full = & (Join-Path $scripts 'build_full_scope_runtime_candidate_chain_v21.ps1') `
        -OutputPath $fullPath -TaskSpecPath $specPath
    $fullText = Get-Content -LiteralPath $fullPath -Raw -Encoding UTF8
    if ($full.status -cne 'PASS' -or -not $fullText.Contains('(list "A1" (list (list "ARC" 0))') -or
        -not $fullText.Contains('(list "B2" (list (list "LINE" 1))')) {
        throw 'PACKAGED_FULL_SCOPE_V21_BUILD_FAILED'
    }

    [pscustomobject]@{
        status='PASS_OFFLINE_PACKAGED_BUILDERS_ONLY'
        built=@('portable_v12','targeted_v40_including_v25_and_v27','full_scope_v21_with_ordinary_v1')
        portable_native_dependency=$check.native_dependency
        cad_calls=0
    }
}
finally {
    # Builders write only to this fresh test directory. Remove its files by
    # literal path and then the empty directory.
    Get-ChildItem -LiteralPath $scratch -File | ForEach-Object { Remove-Item -LiteralPath $_.FullName }
    Remove-Item -LiteralPath $scratch
}
