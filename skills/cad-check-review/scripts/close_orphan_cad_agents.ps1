# Run once at the end of an owned AutoCAD session. Default to inspect only.
[CmdletBinding()]
param(
 [Parameter(Mandatory)][ValidateRange(1,2147483647)][int]$CadProcessId,
 [Parameter(Mandatory)][datetimeoffset]$CadStarted,
 [Parameter(Mandatory)][datetimeoffset]$CadExited,
 [switch]$Apply,
 [switch]$AsJson
)
$ErrorActionPreference='Stop'
$expected=Join-Path ([Environment]::GetFolderPath('CommonProgramFilesX86')) 'Autodesk Shared\AdskLicensing\Current\AdskLicensingAgent\AdskLicensingAgent.exe'
$account=[Security.Principal.WindowsIdentity]::GetCurrent().Name
$session=(Get-Process -Id $PID).SessionId
if($CadStarted -ge $CadExited -or $CadExited -gt [DateTimeOffset]::Now){throw 'Invalid host time interval'}
if(Get-Process -Id $CadProcessId -ErrorAction SilentlyContinue){throw 'CAD PID still present or reused'}
function Get-AgentInventory {
 $script:inventory=@(Get-CimInstance Win32_Process)
 $script:allAgents=@($script:inventory|Where-Object Name -eq 'AdskLicensingAgent.exe')
 $script:possible=@($script:allAgents|Where-Object {
  $created=$_.CreationDate.ToUniversalTime()
  $_.ParentProcessId -eq $CadProcessId -and $created -ge $CadStarted.UtcDateTime -and $created -le $CadExited.UtcDateTime
 })
}
function Write-AgentResult($items) {
 if($AsJson){ConvertTo-Json -InputObject @($items) -Compress -Depth 3}else{$items}
}
if(!(Get-Process -Name AdskLicensingAgent -ErrorAction SilentlyContinue)){Write-AgentResult @{status='no matching residual';count=0};return}
function Confirm-IdleHost {
 $script:svc=Get-CimInstance Win32_Service -Filter "Name='AdskLicensingService'"
 if(!$script:svc -or $script:svc.State -ne 'Running'){throw 'Licensing service unavailable. Leave agents alone.'}
 $sid=$script:svc.ProcessId
 if(@($script:inventory|Where-Object {$_.Name -in @('acad.exe','acadlt.exe','accoreconsole.exe','Revit.exe','Inventor.exe','3dsmax.exe','maya.exe','roamer.exe','dwgviewr.exe') -or ($_.ExecutablePath -match '\\Autodesk\\' -and $_.Name -notin @('AdskLicensingAgent.exe','AdskLicensingService.exe','AdAppMgrSvc.exe','senddmp.exe'))}).Count){throw 'Autodesk application present. Defer.'}
 $links=@(Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue)
 if(!$links){throw 'TCP inventory unavailable'}
 $server=@($links|Where-Object OwningProcess -eq $sid)
 $peers=@{}
 foreach($link in $server){
  if($link.LocalAddress -notin '127.0.0.1','::1' -or $link.RemoteAddress -ne $link.LocalAddress){throw 'Other service connection. Defer.'}
  $peer=@($links|Where-Object {$_.LocalPort -eq $link.RemotePort -and $_.RemotePort -eq $link.LocalPort -and $_.LocalAddress -eq $link.RemoteAddress -and $_.RemoteAddress -eq $link.LocalAddress})
  if($peer.Count -ne 1 -or $peer[0].OwningProcess -notin $script:allAgents.ProcessId){throw 'Other licensing client present. Defer.'}
  $peers[[int]$peer[0].OwningProcess]=$true
 }
 return $peers
}
Get-AgentInventory
if(!$possible.Count){Write-AgentResult @{status='no matching residual';count=0};return}
$sig=Get-AuthenticodeSignature -LiteralPath $expected
if($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch '^CN="?Autodesk,'){throw 'Unexpected publisher or path'}
$before=@{}
foreach($ag in $possible){$before[[int]$ag.ProcessId]=$ag}
Start-Sleep -Seconds 3
Get-AgentInventory
if(!$possible.Count){Write-AgentResult @{status='already exited';count=0};return}
$peers=Confirm-IdleHost
$serviceID=$svc.ProcessId
$myAgents=@(Get-Process -Name AdskLicensingAgent -IncludeUserName |Where-Object UserName -eq $account|Select-Object -ExpandProperty Id)
$results=foreach($ag in $possible){
 $id=[int]$ag.ProcessId
 $prev=$before[$id]
 $p=Get-Process -Id $id -ErrorAction SilentlyContinue
 $reason='review'
 if(!$p){$reason='gone'}
 elseif(!$prev -or $prev.CreationDate -ne $ag.CreationDate -or $prev.KernelModeTime -ne $ag.KernelModeTime -or $prev.UserModeTime -ne $ag.UserModeTime){$reason='new or busy'}
 elseif($ag.SessionId -ne $session -or $ag.ExecutablePath -ne $expected -or $ag.CommandLine -notmatch ' -i "?[0-9a-f-]{36}"?$' -or $id -notin $myAgents){$reason='identity'}
 elseif($ag.ParentProcessId -in $inventory.ProcessId -or $id -in $inventory.ParentProcessId -or !$peers[$id]){$reason='parent, child or connection uncertain'}
 else{
  try{
   $null=$p.Handle
   $p.Refresh()
   if($p.HasExited -or $p.Path -ne $expected -or [math]::Abs($p.StartTime.ToUniversalTime().Ticks-$ag.CreationDate.ToUniversalTime().Ticks) -ge 10 -or $p.MainWindowHandle -ne 0 -or $p.TotalProcessorTime.Ticks -ne ([long]$ag.KernelModeTime+[long]$ag.UserModeTime)){$reason='changed or interactive'}
   elseif($Apply){
    if(Get-Process -Name acad,acadlt,accoreconsole,Revit,Inventor,3dsmax,maya,roamer,dwgviewr -ErrorAction SilentlyContinue){throw 'New application launched'}
    if(!(Get-Process -Id $serviceID -ErrorAction SilentlyContinue) -or (Get-Process -Id $ag.ParentProcessId -ErrorAction SilentlyContinue)){throw 'Service or parent changed'}
    Stop-Process -InputObject $p -ErrorAction Stop
    if(!$p.WaitForExit(5000)){throw "Agent $id has not exited"}
    $reason='exited'
   }else{$reason='eligible'}
  }finally{$p.Dispose()}
 }
 [pscustomobject]@{pid=$id;parent=$ag.ParentProcessId;start=$ag.CreationDate.ToString('o');status=$reason;ws=$ag.WorkingSetSize;private=$ag.PrivatePageCount}
}
if($Apply){
 $check=Get-CimInstance Win32_Service -Filter "Name='AdskLicensingService'"
 if($check.State -ne 'Running' -or $check.ProcessId -ne $serviceID){throw 'Service state changed'}
}

Write-AgentResult $results
