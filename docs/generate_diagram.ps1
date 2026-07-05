# Generate AWS Architecture Diagram using .NET System.Drawing
# Run: powershell -ExecutionPolicy Bypass -File docs/generate_diagram.ps1

Add-Type -AssemblyName System.Drawing

$W = 1800; $H = 1100
$bmp = New-Object System.Drawing.Bitmap($W, $H)
$g   = [System.Drawing.Graphics]::FromImage($bmp)
$g.SmoothingMode   = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
$g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAlias

# ── Color palette ─────────────────────────────────────────────────
function HexColor($hex) {
    [System.Drawing.ColorTranslator]::FromHtml($hex)
}
$AWS_DARK       = HexColor "#232F3E"
$AWS_ORANGE     = HexColor "#FF9900"
$BG_COLOR       = HexColor "#F0F4F8"
$LAMBDA_COL     = HexColor "#FF9900"
$BEDROCK_COL    = HexColor "#9B59B6"
$CONNECT_COL    = HexColor "#E91E8C"
$DYNAMO_COL     = HexColor "#4053D6"
$S3_COL         = HexColor "#3F8624"
$POLLY_COL      = HexColor "#01A88D"
$TRANSCRIBE_COL = HexColor "#1A9C3E"
$CW_COL         = HexColor "#E05243"
$IAM_COL        = HexColor "#DD344C"
$SQS_COL        = HexColor "#FF4F00"
$CFN_COL        = HexColor "#1266F1"
$COGNITO_COL    = HexColor "#C7131F"
$FLOW_COL       = HexColor "#E67E22"
$WHITE          = [System.Drawing.Color]::White
$LIGHT_GRAY     = HexColor "#ECEFF1"
$STEP_COL       = HexColor "#C0392B"

# ── Brushes & Pens ────────────────────────────────────────────────
$bgBrush    = New-Object System.Drawing.SolidBrush($BG_COLOR)
$darkBrush  = New-Object System.Drawing.SolidBrush($AWS_DARK)
$whiteBrush = New-Object System.Drawing.SolidBrush($WHITE)
$flowPen    = New-Object System.Drawing.Pen($FLOW_COL, 2.5)
$flowPen.CustomEndCap = New-Object System.Drawing.Drawing2D.AdjustableArrowCap(5, 5)

function MkPen($color, $w=1.5) {
    $p = New-Object System.Drawing.Pen($color, $w)
    $p.CustomEndCap = New-Object System.Drawing.Drawing2D.AdjustableArrowCap(4, 4)
    return $p
}
function MkBrush($color, $alpha=200) {
    $c = [System.Drawing.Color]::FromArgb($alpha, $color.R, $color.G, $color.B)
    return New-Object System.Drawing.SolidBrush($c)
}

# ── Fonts ──────────────────────────────────────────────────────────
$fTitle   = New-Object System.Drawing.Font("Segoe UI", 16, [System.Drawing.FontStyle]::Bold)
$fHeader  = New-Object System.Drawing.Font("Segoe UI", 9,  [System.Drawing.FontStyle]::Bold)
$fSvc     = New-Object System.Drawing.Font("Segoe UI", 7.5,[System.Drawing.FontStyle]::Bold)
$fSub     = New-Object System.Drawing.Font("Segoe UI", 6.5,[System.Drawing.FontStyle]::Regular)
$fStep    = New-Object System.Drawing.Font("Segoe UI", 7,  [System.Drawing.FontStyle]::Regular)
$fLegend  = New-Object System.Drawing.Font("Segoe UI", 6.5,[System.Drawing.FontStyle]::Regular)
$fFooter  = New-Object System.Drawing.Font("Segoe UI", 6.5,[System.Drawing.FontStyle]::Italic)
$fCircle  = New-Object System.Drawing.Font("Segoe UI", 8,  [System.Drawing.FontStyle]::Bold)

# ── Draw background ────────────────────────────────────────────────
$g.FillRectangle($bgBrush, 0, 0, $W, $H)

# Outer AWS cloud border
$outerPen = New-Object System.Drawing.Pen($AWS_DARK, 3)
$g.DrawRoundedRectangle = {
    param($pen, $x, $y, $w, $h, $r)
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $path.AddArc($x, $y, $r*2, $r*2, 180, 90)
    $path.AddArc($x+$w-$r*2, $y, $r*2, $r*2, 270, 90)
    $path.AddArc($x+$w-$r*2, $y+$h-$r*2, $r*2, $r*2, 0, 90)
    $path.AddArc($x, $y+$h-$r*2, $r*2, $r*2, 90, 90)
    $path.CloseFigure()
    $g.DrawPath($pen, $path)
}

function RoundRect($pen, $brush, $x, $y, $w, $h, $r=12) {
    $path = New-Object System.Drawing.Drawing2D.GraphicsPath
    $path.AddArc($x, $y, $r*2, $r*2, 180, 90)
    $path.AddArc($x+$w-$r*2, $y, $r*2, $r*2, 270, 90)
    $path.AddArc($x+$w-$r*2, $y+$h-$r*2, $r*2, $r*2, 0, 90)
    $path.AddArc($x, $y+$h-$r*2, $r*2, $r*2, 90, 90)
    $path.CloseFigure()
    if ($brush) { $g.FillPath($brush, $path) }
    if ($pen)   { $g.DrawPath($pen,   $path) }
}

# AWS banner
$bannerBrush = New-Object System.Drawing.SolidBrush($AWS_DARK)
$g.FillRectangle($bannerBrush, 0, 0, $W, 48)
$g.DrawString("aws", $fTitle, $whiteBrush, 14, 8)
$g.DrawString("AI Voice IVR Platform - AWS Architecture", 
    (New-Object System.Drawing.Font("Segoe UI",14,[System.Drawing.FontStyle]::Bold)),
    (New-Object System.Drawing.SolidBrush($AWS_ORANGE)), 100, 10)
$g.DrawString("Amazon Connect  |  Bedrock Claude 3  |  Transcribe  |  Polly  |  Lambda  |  DynamoDB  |  S3  |  CloudFormation  |  CloudWatch  |  IAM",
    $fSub, $whiteBrush, 650, 16)

# ── Cluster boxes ─────────────────────────────────────────────────
# Customer AWS Account
$custPen   = New-Object System.Drawing.Pen((HexColor "#1A73E8"), 2)
$custPen.DashStyle = [System.Drawing.Drawing2D.DashStyle]::Dash
$custBrush = MkBrush (HexColor "#1A73E8") 15
RoundRect $custPen $custBrush 20 60 1150 1010 20
$g.DrawString("Customer's AWS Account", $fHeader,
    (New-Object System.Drawing.SolidBrush((HexColor "#1A73E8"))), 35, 68)

# Auth sub-cluster
$authPen = New-Object System.Drawing.Pen((HexColor "#9B59B6"), 1.5)
$authPen.DashStyle = [System.Drawing.Drawing2D.DashStyle]::DashDot
$authBrush = MkBrush (HexColor "#9B59B6") 12
RoundRect $authPen $authBrush 35 90 320 160 12
$g.DrawString("Authentication", $fSub,
    (New-Object System.Drawing.SolidBrush((HexColor "#9B59B6"))), 48, 96)

# Step Functions cluster
$sfPen = New-Object System.Drawing.Pen($STEP_COL, 2)
$sfBrush = MkBrush $STEP_COL 15
RoundRect $sfPen $sfBrush 620 90 520 380 15
$g.DrawString("AWS Step Functions Workflow", $fHeader,
    (New-Object System.Drawing.SolidBrush($STEP_COL)), 635, 98)

# AWS Managed Account
$mgtPen = New-Object System.Drawing.Pen($FLOW_COL, 2)
$mgtPen.DashStyle = [System.Drawing.Drawing2D.DashStyle]::Dash
$mgtBrush = MkBrush $FLOW_COL 12
RoundRect $mgtPen $mgtBrush 1190 60 590 1010 20
$g.DrawString("AWS Managed Account", $fHeader,
    (New-Object System.Drawing.SolidBrush($FLOW_COL)), 1205, 68)

# ── Service box helper ─────────────────────────────────────────────
function ServiceBox($x, $y, $w, $h, $color, $label, $sublabel, $emoji) {
    $bdr = New-Object System.Drawing.Pen($color, 2)
    $fill = MkBrush $color 35
    RoundRect $bdr $fill $x $y $w $h 10
    # colored top band
    $band = MkBrush $color 200
    $bandPath = New-Object System.Drawing.Drawing2D.GraphicsPath
    $bandPath.AddArc($x, $y, 20, 20, 180, 90)
    $bandPath.AddArc($x+$w-20, $y, 20, 20, 270, 90)
    $bandPath.AddLine($x+$w, $y+30, $x, $y+30)
    $bandPath.CloseFigure()
    $g.FillPath($band, $bandPath)
    # emoji/icon
    $ef = New-Object System.Drawing.Font("Segoe UI Emoji", 10)
    $g.DrawString($emoji, $ef, $whiteBrush, ($x + $w/2 - 10), ($y + 4))
    # label
    $sf = New-Object System.Drawing.StringFormat
    $sf.Alignment = [System.Drawing.StringAlignment]::Center
    $sf.LineAlignment = [System.Drawing.StringAlignment]::Center
    $labelRect = New-Object System.Drawing.RectangleF($x, ($y+32), $w, ($h-38))
    $g.DrawString($label, $fSvc, $darkBrush, $labelRect, $sf)
    if ($sublabel) {
        $subRect = New-Object System.Drawing.RectangleF($x, ($y+$h-22), $w, 20)
        $g.DrawString($sublabel, $fSub,
            (New-Object System.Drawing.SolidBrush((HexColor "#555555"))), $subRect, $sf)
    }
}

# ── Arrow helper ──────────────────────────────────────────────────
function Arrow($x1,$y1,$x2,$y2,$color,$lw=1.8,$num=0,$lbl="") {
    $pen = New-Object System.Drawing.Pen($color, $lw)
    $pen.CustomEndCap = New-Object System.Drawing.Drawing2D.AdjustableArrowCap(5,5)
    $g.DrawLine($pen, $x1, $y1, $x2, $y2)
    if ($lbl) {
        $mx = ($x1+$x2)/2; $my = ($y1+$y2)/2 - 10
        $g.DrawString($lbl, $fStep,
            (New-Object System.Drawing.SolidBrush($color)), $mx, $my)
    }
    if ($num -gt 0) {
        $cx = [int](($x1+$x2)/2); $cy = [int](($y1+$y2)/2)
        $circleBrush = New-Object System.Drawing.SolidBrush($FLOW_COL)
        $circlePen   = New-Object System.Drawing.Pen($WHITE, 1.5)
        $g.FillEllipse($circleBrush, ($cx-13), ($cy-13), 26, 26)
        $g.DrawEllipse($circlePen,   ($cx-13), ($cy-13), 26, 26)
        $sf = New-Object System.Drawing.StringFormat
        $sf.Alignment = [System.Drawing.StringAlignment]::Center
        $sf.LineAlignment = [System.Drawing.StringAlignment]::Center
        $g.DrawString([string]$num, $fCircle, $whiteBrush,
            (New-Object System.Drawing.RectangleF(($cx-13),($cy-13),26,26)), $sf)
    }
}

# ══════════════════════════════════════════════════════════════════
# DRAW SERVICE BOXES
# ══════════════════════════════════════════════════════════════════

# Auth cluster
ServiceBox 45  110 130 110 $COGNITO_COL  "Amazon Cognito"   "Auth"        "🔐"
ServiceBox 195 110 130 110 (HexColor "#7D3C98") "OpenID Connect" "Federation" "🔑"

# User
$g.DrawString("👤", (New-Object System.Drawing.Font("Segoe UI Emoji",22)), $darkBrush, 55, 820)
$g.DrawString("User / Caller", $fSvc, $darkBrush, 42, 870)

# Amazon Connect
ServiceBox 35  290 160 110 $CONNECT_COL  "Amazon Connect"   "Telephony"   "📞"

# Amazon Transcribe
ServiceBox 35  440 160 110 $TRANSCRIBE_COL "Amazon Transcribe" "ASR"       "🎙️"

# Lambda Orchestrator
ServiceBox 250 290 160 110 $LAMBDA_COL   "AWS Lambda"        "Orchestrator" "λ"

# CloudWatch
ServiceBox 35  590 150 100 $CW_COL       "CloudWatch"        "Monitoring"   "📊"

# IAM
ServiceBox 205 590 150 100 $IAM_COL      "AWS IAM"           "Roles"        "🛡️"

# SQS
ServiceBox 35  720 150 100 $SQS_COL      "Amazon SQS"        "DLQ/Queue"    "📨"

# S3
ServiceBox 205 720 150 100 $S3_COL       "Amazon S3"         "Audio/KB"     "🪣"

# DynamoDB
ServiceBox 400 590 160 110 $DYNAMO_COL   "Amazon DynamoDB"   "Sessions"     "🗄️"

# Amazon Polly
ServiceBox 400 440 160 110 $POLLY_COL    "Amazon Polly"      "TTS"          "🔊"

# CloudFront
ServiceBox 250 720 150 100 $CFN_COL      "CloudFront"        "CDN"          "🌐"

# Step Functions inner — Lambda LLM
ServiceBox 640 130 170 120 $LAMBDA_COL   "AWS Lambda"        "LLM Handler"  "λ"

# Step Functions inner — Bedrock Claude
ServiceBox 640 290 170 120 $BEDROCK_COL  "Amazon Bedrock"    "Claude 3"     "🤖"

# Step Functions inner — CloudFormation
ServiceBox 860 130 160 110 $CFN_COL      "CloudFormation"    "IaC Deploy"   "📋"

# Step Functions inner — Bedrock KB
ServiceBox 860 290 160 110 (HexColor "#8E44AD") "Bedrock KB" "RAG"          "📚"

# ── AWS Managed Account boxes ─────────────────────────────────────
ServiceBox 1210 90  170 110 $S3_COL       "S3 Replication"    "Component"    "🪣"
ServiceBox 1410 90  170 110 $DYNAMO_COL   "DynamoDB Repl."    "Component"    "🗄️"
ServiceBox 1210 240 170 120 $S3_COL       "Amazon S3"         "Model Artifacts" "🪣"
ServiceBox 1410 240 170 110 (HexColor "#E74C3C") "ECR Replication" "Component" "📦"
ServiceBox 1210 400 170 120 (HexColor "#E74C3C") "Amazon ECR"  "Docker Images" "🐳"
ServiceBox 1410 400 170 110 (HexColor "#C0392B") "ECR Docker"  "Image"        "🐋"
ServiceBox 1210 560 170 110 $LAMBDA_COL   "Lambda Layers"     "Shared Utils"  "λ"
ServiceBox 1410 560 170 110 $BEDROCK_COL  "Bedrock Models"    "Foundation"    "🤖"
ServiceBox 1210 710 170 110 $CFN_COL      "CloudFormation"    "Templates"     "📋"
ServiceBox 1410 710 170 110 $CW_COL       "CloudWatch Logs"   "Aggregation"   "📊"

# ══════════════════════════════════════════════════════════════════
# ARROWS — Numbered flow
# ══════════════════════════════════════════════════════════════════
Arrow  95  870  95  410  $FLOW_COL  2.5  1  ""      # 1 User → Transcribe
Arrow 130  150 130  290  (HexColor "#9B59B6") 2.0 2 "" # 2 Cognito → Connect
Arrow  95  870 115  400  $CONNECT_COL 2.0 3 ""         # 3 User → Connect
Arrow 195  350 250  350  $LAMBDA_COL  2.5 4 ""         # 4 Connect → Orchestrator
Arrow 410  350 640  190  $STEP_COL    2.5 5 ""         # 5 Orchestrator → Lambda LLM
Arrow 1210 300 1020 350  $S3_COL      2.0 6 ""         # 6 S3 Managed → CloudFormation
Arrow 1210 460  830 350  (HexColor "#E74C3C") 2.0 7 "" # 7 ECR → Lambda
Arrow 410  400  480 600  $DYNAMO_COL  2.5 8 ""         # 8 Orchestrator → DynamoDB

# Internal flows
Arrow 195  500 250  500  $TRANSCRIBE_COL 1.5 0 "transcript"
Arrow 410  500 195  500  $POLLY_COL      1.5 0 "audio URL"
Arrow 725  250 725  290  $BEDROCK_COL    1.5 0 "invoke"
Arrow 810  190 860  190  $CFN_COL        1.5 0 "deploy"
Arrow 810  350 860  350  (HexColor "#8E44AD") 1.5 0 "RAG"
Arrow 560  700 560  560  $S3_COL         1.5 0 "store"
Arrow 330  760 330  700  $SQS_COL        1.5 0 "queue"

# Cross-account arrows
Arrow 1190 300 1020 300  $AWS_ORANGE  1.5 0 "templates"
Arrow 1190 770 1130 770  $CFN_COL     1.5 0 "deploy"

# ══════════════════════════════════════════════════════════════════
# LEGEND BOX
# ══════════════════════════════════════════════════════════════════
$lgRect = New-Object System.Drawing.RectangleF(35, 850, 560, 195)
$lgBrush = MkBrush $AWS_DARK 18
$lgPen   = New-Object System.Drawing.Pen($AWS_DARK, 1)
RoundRect $lgPen $lgBrush 35 850 560 195 8
$g.DrawString("Legend", $fHeader, $darkBrush, 48, 858)

$items = @(
    @{c=$CONNECT_COL;     l="Amazon Connect (Telephony)"},
    @{c=$BEDROCK_COL;     l="Amazon Bedrock / Claude 3"},
    @{c=$TRANSCRIBE_COL;  l="Amazon Transcribe (ASR)"},
    @{c=$POLLY_COL;       l="Amazon Polly (TTS)"},
    @{c=$DYNAMO_COL;      l="Amazon DynamoDB"},
    @{c=$S3_COL;          l="Amazon S3"},
    @{c=$LAMBDA_COL;      l="AWS Lambda"},
    @{c=$CFN_COL;         l="AWS CloudFormation"},
    @{c=$CW_COL;          l="Amazon CloudWatch"},
    @{c=$IAM_COL;         l="AWS IAM"}
)
for ($i=0; $i -lt $items.Count; $i++) {
    $col = $i % 5; $row = [int]($i / 5)
    $lx = 48 + $col * 108; $ly = 878 + $row * 22
    $b = MkBrush $items[$i].c 220
    $g.FillRectangle($b, $lx, $ly+2, 16, 12)
    $g.DrawString($items[$i].l, $fLegend, $darkBrush, ($lx+20), $ly)
}

# ══════════════════════════════════════════════════════════════════
# FLOW STEPS
# ══════════════════════════════════════════════════════════════════
$steps = @(
    "① Caller dials → CloudFront / CDN entry point",
    "② Cognito authenticates caller identity",
    "③ Call enters Amazon Connect (PSTN/SIP)",
    "④ Connect invokes Lambda Bot Orchestrator",
    "⑤ Orchestrator triggers Step Functions workflow",
    "⑥ S3 templates fed to CloudFormation deploy",
    "⑦ ECR container image pulled for Lambda",
    "⑧ Session + ticket state written to DynamoDB"
)
$stepsRect = New-Object System.Drawing.RectangleF(620, 490, 500, 200)
$stepsBrush = MkBrush $FLOW_COL 15
$stepsPen   = New-Object System.Drawing.Pen($FLOW_COL, 1.2)
RoundRect $stepsPen $stepsBrush 620 480 500 200 8
$g.DrawString("Call Flow Steps", $fHeader,
    (New-Object System.Drawing.SolidBrush($FLOW_COL)), 635, 488)
for ($i=0; $i -lt $steps.Count; $i++) {
    $g.DrawString($steps[$i], $fStep, $darkBrush, 638, (508 + $i*22))
}

# ══════════════════════════════════════════════════════════════════
# FOOTER
# ══════════════════════════════════════════════════════════════════
$footerBrush = MkBrush $AWS_DARK 180
$g.FillRectangle($footerBrush, 0, 1070, $W, 30)
$g.DrawString(
    "AI Voice IVR Platform  |  ARM EDUCATIONS (OPC) PRIVATE LIMITED  |  AWS Well-Architected Framework  |  Python / Lambda / Bedrock Claude 3 / Amazon Connect",
    $fFooter, $whiteBrush, 20, 1078)

# ── Save ──────────────────────────────────────────────────────────
$outPath = Join-Path $PSScriptRoot "architecture_diagram.png"
$bmp.Save($outPath, [System.Drawing.Imaging.ImageFormat]::Png)
$g.Dispose(); $bmp.Dispose()
Write-Host "Architecture diagram saved: $outPath"
