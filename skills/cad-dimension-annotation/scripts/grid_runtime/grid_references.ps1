param([string]$Library,[string]$Drawing)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
[Text.Encoding]::RegisterProvider([Text.CodePagesEncodingProvider]::Instance)
[void][Reflection.Assembly]::LoadFrom($Library)
$doc=[ACadSharp.IO.DwgReader]::Read($Drawing,[ACadSharp.IO.DwgReaderConfiguration]::new(),$null)
$orphans=[Collections.Generic.List[string]]::new()
$refs=[Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
foreach ($block in $doc.BlockRecords) {
    $external=$block.BlockEntity.XRefPath
    # An ordinary native block may store its name in XRefPath, e.g. AR3_INFO.
    if(([int]$block.Flags -bor [int]$block.BlockEntity.Flags) -band 12) {
        if(-not $external){throw "External block without path: $($block.Name)"}
        [void]$refs.Add($external)
        continue
    }
    foreach ($e in $block.Entities) {
        if ($e.ObjectName -eq 'IMAGE') {
            if ($null -eq $e.Definition) { $orphans.Add($e.Handle.ToString('X'));continue }
            if (-not $e.Definition.FileName) { throw "Image path unavailable: $($e.Handle)" }
            [void]$refs.Add([string]$e.Definition.FileName)
        }
    }
}
[ordered]@{drawing=$Drawing;references=@($refs);orphans=@($orphans)}|ConvertTo-Json -Depth 4 -Compress
