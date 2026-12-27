param([string]$Destination = "$PSScriptRoot\evidence\source.mp4")
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$ff = if ($env:LAZYCLIP_FFMPEG) { $env:LAZYCLIP_FFMPEG } else { "$env:LOCALAPPDATA\LazyClipEngine\tools-v1\ffmpeg.exe" }
$dest = [IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $dest) { throw "Destination already exists: $dest" }
$parent = [IO.Path]::GetDirectoryName($dest)
[IO.Directory]::CreateDirectory($parent) | Out-Null
$temp = [IO.Directory]::CreateDirectory((Join-Path $parent ([Guid]::NewGuid().ToString()))).FullName
# Original narration written for this test. Make a neutral, moving video test pattern.
$paragraphs = @(
    'How can you find a hidden water leak at home? Turn off every tap and take a picture of the water meter. Wait ten minutes without using any water. If the number changes, water is moving somewhere. That simple test gives you a reason to investigate.',
    'How do you keep fresh bread for a whole week? Slice the loaf while it is still fresh. Freeze the slices in a sealed bag with the air pressed out. Take out one slice in the morning and put it straight into the toaster. Your breakfast is ready in minutes.',
    'Why do tiny seeds sometimes fail to grow? A deep hole can use up the energy in the seed before the first leaf reaches sunlight. Read the planting depth on the packet. Cover the seed gently, water the soil, and mark the row so you can find it again.'
)
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $synth.SelectVoice('Microsoft David Desktop')
    $synth.Rate = 0
    $speech = New-Object System.Speech.Synthesis.PromptBuilder
    foreach ($line in $paragraphs) {
        $speech.AppendText($line)
        $speech.AppendBreak([TimeSpan]::FromSeconds(2))
    }
    $wav = Join-Path $temp 'demo.wav'
    $synth.SetOutputToWaveFile($wav)
    $synth.Speak($speech)
    $synth.SetOutputToNull()
    & $ff -nostdin -n -v error -f lavfi -i 'testsrc2=size=640x360:rate=24' -i $wav -shortest -c:v libx264 -preset ultrafast -crf 30 -c:a aac $dest
    if ($LASTEXITCODE -ne 0) { throw "FFmpeg fixture generation failed" }
} finally {
    $synth.Dispose()
    if (Test-Path -LiteralPath (Join-Path $temp 'demo.wav')) { Remove-Item -LiteralPath (Join-Path $temp 'demo.wav') }
    [IO.Directory]::Delete($temp)
}
Write-Output $dest

