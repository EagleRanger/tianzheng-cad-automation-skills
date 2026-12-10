param([string]$ImagePath,[int]$X0=0,[int]$Y0=0,[int]$X1=-1,[int]$Y1=-1)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$img=[Drawing.Bitmap]::new($ImagePath)
try {
    if ($X1 -lt 0 -and $Y1 -lt 0) { $pad=[Math]::Min(20,[Math]::Floor([Math]::Min($img.Width,$img.Height)/40)); $X0=$pad; $Y0=$pad; $X1=$img.Width-$pad; $Y1=$img.Height-$pad }
    if ($X0 -lt 0 -or $Y0 -lt 0 -or $X1 -gt $img.Width -or $Y1 -gt $img.Height -or $X1 -le $X0 -or $Y1 -le $Y0) { throw 'invalid crop' }
    $w=$X1-$X0; $h=$Y1-$Y0
    $image=[Drawing.Bitmap]::new($w,$h,[Drawing.Imaging.PixelFormat]::Format24bppRgb)
    try {
        $g=[Drawing.Graphics]::FromImage($image)
        try {
            $g.Clear([Drawing.Color]::White)
            $dest=[Drawing.Rectangle]::new(0,0,$w,$h)
            $src=[Drawing.Rectangle]::new($X0,$Y0,$w,$h)
            $g.DrawImage($img,$dest,$src,[Drawing.GraphicsUnit]::Pixel)
        } finally { $g.Dispose() }
        $bb=$image.LockBits($dest,[Drawing.Imaging.ImageLockMode]::ReadOnly,$image.PixelFormat)
        try {
            $row=[byte[]]::new($w*3)
            [Runtime.InteropServices.Marshal]::Copy($bb.Scan0,$row,0,$row.Length)
            $expected=[byte[]]::new($row.Length)
            for($i=0;$i -lt $row.Length;$i++){ $expected[$i]=$row[$i%3] }
            $uniform=[Convert]::ToBase64String($expected)
            for($y=0;$y -lt $h;$y++){
                [Runtime.InteropServices.Marshal]::Copy([IntPtr]::Add($bb.Scan0,$y*$bb.Stride),$row,0,$row.Length)
                if([Convert]::ToBase64String($row) -cne $uniform){ '1';return }
            }
            '0'
        } finally { $image.UnlockBits($bb) }
    } finally { $image.Dispose() }
} finally { $img.Dispose() }
