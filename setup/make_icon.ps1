# Draws app\icon.ico (a controller with "X2") with what ships with Windows.
#   powershell -ExecutionPolicy Bypass -File setup\make_icon.ps1 [-Preview sheet.png]
param([string]$Preview = "")
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

function New-Brush($hex) { New-Object Drawing.SolidBrush ([Drawing.ColorTranslator]::FromHtml($hex)) }
function Add-Dot($g, $hex, $x, $y, $r) { $b = New-Brush $hex; $g.FillEllipse($b, [single]($x - $r), [single]($y - $r), [single](2 * $r), [single](2 * $r)); $b.Dispose() }

function New-Picture([int]$size) {
    $small = $size -le 24
    $big = New-Object Drawing.Bitmap 1024, 1024
    $g = [Drawing.Graphics]::FromImage($big)
    $g.SmoothingMode = 'AntiAlias'
    $g.ScaleTransform(4, 4)                      # drawn on a 256 x 256 grid

    # body: two round grips joined by a bar, outlined in dark
    $shapes = 1..4 | ForEach-Object { New-Object Drawing.Drawing2D.GraphicsPath }
    $shapes[0].AddEllipse(8, 34, 104, 104)
    $shapes[1].AddEllipse(144, 34, 104, 104)
    $shapes[2].AddRectangle((New-Object Drawing.Rectangle 60, 44, 136, 80))
    $left = [Drawing.PointF[]]@((New-Object Drawing.PointF 10, 92), (New-Object Drawing.PointF 18, 190), (New-Object Drawing.PointF 40, 214), (New-Object Drawing.PointF 62, 190), (New-Object Drawing.PointF 92, 120))
    $right = [Drawing.PointF[]]@($left | ForEach-Object { New-Object Drawing.PointF (256 - $_.X), $_.Y })
    [array]::Reverse($right)
    $shapes[3].AddClosedCurve($left, 0.35)
    $shapes[3].AddClosedCurve($right, 0.35)
    $edge = New-Object Drawing.Pen ([Drawing.ColorTranslator]::FromHtml('#2a2358')), 12
    $edge.LineJoin = 'Round'
    foreach ($shape in $shapes) { $g.DrawPath($edge, $shape) }
    $fill = New-Object Drawing.Drawing2D.LinearGradientBrush (New-Object Drawing.Point 0, 30), (New-Object Drawing.Point 0, 220), ([Drawing.ColorTranslator]::FromHtml('#8577e0')), ([Drawing.ColorTranslator]::FromHtml('#5546b0'))
    foreach ($shape in $shapes) { $g.FillPath($fill, $shape) }

    # stick on the left, buttons on the right
    Add-Dot $g '#3a3170' 60 84 34
    Add-Dot $g '#d9dbe4' 60 84 25
    if (-not $small) { Add-Dot $g '#b4b7c6' 60 84 14 }
    Add-Dot $g '#25b59a' 196 84 23
    if ($small) {
        Add-Dot $g '#e2474b' 160 106 13
    } else {
        Add-Dot $g '#e2474b' 162 104 11
        Add-Dot $g '#d9dbe4' 229 76 9
        Add-Dot $g '#d9dbe4' 190 49 9
        Add-Dot $g '#d9dbe4' 128 80 7
    }

    # X2, between the grips
    $text = New-Object Drawing.Drawing2D.GraphicsPath
    $family = New-Object Drawing.FontFamily 'Arial Black'
    $format = New-Object Drawing.StringFormat ([Drawing.StringFormat]::GenericTypographic)
    $text.AddString('X2', $family, 0, 100, (New-Object Drawing.PointF 0, 0), $format)
    $box = $text.GetBounds()
    $wide = if ($small) { 168 } else { 136 }
    $tall = if ($small) { 116 } else { 98 }
    $move = New-Object Drawing.Drawing2D.Matrix
    $move.Translate([single](128 - $wide / 2), [single](244 - $tall))
    $move.Scale([single]($wide / $box.Width), [single]($tall / $box.Height))
    $move.Translate(-$box.X, -$box.Y)
    $text.Transform($move)
    $pen = New-Object Drawing.Pen ([Drawing.ColorTranslator]::FromHtml('#17132f')), $(if ($small) { 26 } else { 20 })
    $pen.LineJoin = 'Round'
    $g.DrawPath($pen, $text)
    $yellow = New-Brush '#ffd23f'
    $g.FillPath($yellow, $text)
    $g.Dispose()

    $out = New-Object Drawing.Bitmap $size, $size
    $h = [Drawing.Graphics]::FromImage($out)
    $h.InterpolationMode = 'HighQualityBicubic'
    $h.PixelOffsetMode = 'HighQuality'
    $step = $big                                 # halve repeatedly, so small sizes stay crisp
    while ($step.Width -ge 4 * $size) {
        $half = New-Object Drawing.Bitmap ([int]($step.Width / 2)), ([int]($step.Width / 2))
        $k = [Drawing.Graphics]::FromImage($half)
        $k.InterpolationMode = 'HighQualityBilinear'; $k.PixelOffsetMode = 'HighQuality'
        $k.DrawImage($step, 0, 0, $half.Width, $half.Height); $k.Dispose()
        $step = $half
    }
    $h.DrawImage($step, 0, 0, $size, $size)
    $h.Dispose()
    return $out
}

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$sizes = 16, 20, 24, 32, 40, 48, 64, 256
$pictures = $sizes | ForEach-Object { New-Picture $_ }

$images = foreach ($p in $pictures) {
    $m = New-Object IO.MemoryStream
    if ($p.Width -ge 256) {
        $p.Save($m, [Drawing.Imaging.ImageFormat]::Png)
    } else {                                     # plain 32-bit bitmap: every Windows tool reads it
        $w = New-Object IO.BinaryWriter $m
        $n = $p.Width
        $mask = [int][math]::Ceiling($n / 32) * 4 * $n
        $w.Write([int]40); $w.Write([int]$n); $w.Write([int](2 * $n)); $w.Write([int16]1); $w.Write([int16]32)
        $w.Write([int]0); $w.Write([int](4 * $n * $n + $mask)); 1..4 | ForEach-Object { $w.Write([int]0) }
        for ($y = $n - 1; $y -ge 0; $y--) { for ($x = 0; $x -lt $n; $x++) { $w.Write([int]$p.GetPixel($x, $y).ToArgb()) } }
        $w.Write((New-Object byte[] $mask)); $w.Flush()
    }
    , $m.ToArray()
}
$file = [IO.File]::Create((Join-Path $root 'app\icon.ico'))
$w = New-Object IO.BinaryWriter $file
$w.Write([int16]0); $w.Write([int16]1); $w.Write([int16]$sizes.Count)
$at = 6 + 16 * $sizes.Count
for ($i = 0; $i -lt $sizes.Count; $i++) {
    $n = $sizes[$i] % 256
    $w.Write([byte]$n); $w.Write([byte]$n); $w.Write([int16]0); $w.Write([int16]1); $w.Write([int16]32)
    $w.Write([int]$images[$i].Length); $w.Write([int]$at)
    $at += $images[$i].Length
}
foreach ($d in $images) { $w.Write([byte[]]$d) }
$w.Close()

if ($Preview) {
    $sheet = New-Object Drawing.Bitmap 900, 300
    $g = [Drawing.Graphics]::FromImage($sheet)
    $g.Clear([Drawing.Color]::FromArgb(235, 235, 238))
    $dark = New-Brush '#202124'
    $g.FillRectangle($dark, 450, 0, 450, 300)
    $g.InterpolationMode = 'NearestNeighbor'; $g.PixelOffsetMode = 'Half'
    foreach ($x0 in 0, 450) {
        $g.DrawImage($pictures[7], $x0 + 5, 5, 200, 200)
        $g.DrawImage($pictures[0], $x0 + 215, 10, 96, 96)
        $g.DrawImage($pictures[3], $x0 + 320, 10, 96, 96)
        $x = $x0 + 215
        foreach ($k in 0, 2, 3, 5, 6) { $g.DrawImage($pictures[$k], $x, 130, $sizes[$k], $sizes[$k]); $x += $sizes[$k] + 8 }
    }
    $sheet.Save($Preview, [Drawing.Imaging.ImageFormat]::Png)
}
"icon.ico: $($sizes -join ', ') pixels, $((Get-Item (Join-Path $root 'app\icon.ico')).Length) bytes"
