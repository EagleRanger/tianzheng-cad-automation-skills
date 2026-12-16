param([Parameter(Mandatory)][string]$Drawing,[Parameter(Mandatory)][string]$Library,[Parameter(Mandatory)][string]$Expected)
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
[Text.Encoding]::RegisterProvider([Text.CodePagesEncodingProvider]::Instance)
[void][Reflection.Assembly]::LoadFrom($Library)
$before=Get-Item -LiteralPath $Drawing
if ((Get-FileHash -LiteralPath $Drawing -Algorithm SHA256).Hash -ne $Expected){throw "Wrong drawing revision"}
$d=[ACadSharp.IO.DwgReader]::Read($Drawing,[ACadSharp.IO.DwgReaderConfiguration]::new(),$null)
$defs=@{}
$inputMap=[Console]::In.ReadToEnd()|ConvertFrom-Json
$selected=@{}
foreach($h in $inputMap.handles){$selected[$h]=1}
$pa=[Collections.Generic.List[object]]::new()
$trees=[Collections.Generic.List[object]]::new()
foreach ($e in $d.Entities){
 $id=$e.Handle.ToString('X')
 if($e.ObjectName -in 'TEXT','MTEXT' -and ($e.Value -as [string]).Trim() -eq $inputMap.code){
    $pa.Add([ordered]@{h=$id;layer=$e.Layer.Name;text=$e.Value;style=$e.Style.Name;point=@($e.InsertPoint.X,$e.InsertPoint.Y);alignment=@($e.AlignmentPoint.X,$e.AlignmentPoint.Y);horizontal=[string]$e.HorizontalAlignment;vertical=[string]$e.VerticalAlignment;height=$e.Height;width=$e.WidthFactor;theta=$e.Rotation;visible=(-not $e.IsInvisible)})
 }
 if ($e.ObjectName -ne 'INSERT' -or -not $selected.ContainsKey($id)){continue}
 $b=$e.Block;$ref=$b.Handle.ToString('X')
 if(-not $defs.ContainsKey($ref)){
    $circles=@(foreach($c in $b.Entities){
      if($c.ObjectName -eq 'CIRCLE' -and -not $c.IsInvisible){
        [ordered]@{h=$c.Handle.ToString('X');center=@($c.Center.X,$c.Center.Y);r=$c.Radius}
      }
    })
    $defs[$ref]=[ordered]@{name=$b.Name;origin=@($b.BlockEntity.BasePoint.X,$b.BlockEntity.BasePoint.Y);circles=$circles}
 }
 $trees.Add([ordered]@{h=$id;block=$ref;point=@($e.InsertPoint.X,$e.InsertPoint.Y);scale=@($e.XScale,$e.YScale);theta=$e.Rotation;normal=@($e.Normal.X,$e.Normal.Y,$e.Normal.Z);visible=(-not $e.IsInvisible)})
}
$after=Get-Item -LiteralPath $Drawing
if($before.Length -ne $after.Length -or $before.LastWriteTimeUtc -ne $after.LastWriteTimeUtc){throw "Drawing changed during survey"}
[ordered]@{sha=$Expected;definitions=$defs;trees=$trees;codes=$pa}|ConvertTo-Json -Depth 7 -Compress
