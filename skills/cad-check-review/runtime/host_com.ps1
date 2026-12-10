# Resolve a versioned COM registration using the exact executable of this process.
function Get-HostProgId($Process, [string]$Configured) {
    $exe = $Process.MainModule.FileName
    $version = [Diagnostics.FileVersionInfo]::GetVersionInfo($exe)
    $base = 'AutoCAD.Application.' + $version.ProductMajorPart
    $exact = $base + '.' + $version.ProductMinorPart
    $choices = @($exact, $base)
    if ($Configured) {
        if ($Configured -notin $choices) { throw 'ENV_COM_ABI_UNVALIDATED' }
        $choices = @($Configured)
    }
    foreach ($id in $choices) {
        $cls = [Microsoft.Win32.Registry]::GetValue("HKEY_CLASSES_ROOT\$id\CLSID", '', $null)
        if (-not $cls) { continue }
        $cmd = [Microsoft.Win32.Registry]::GetValue("HKEY_CLASSES_ROOT\CLSID\$cls\LocalServer32", '', $null)
        if ($cmd -match '^\s*(?:"([^"]+\.exe)"|(.+?\.exe))(?:\s|$)') {
            $server = if ($Matches[1]) { $Matches[1] } else { $Matches[2] }
            if ([string]::Equals([IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($server)), $exe, [StringComparison]::OrdinalIgnoreCase)) { return $id }
        }
    }
    throw 'ENV_COM_SERVER_MISMATCH'
}
