"""
AI Voice IVR Platform - AWS Architecture Diagram
Generates a professional architecture diagram matching AWS style
with numbered flow steps, service groupings, and color coding.

Requirements:
    pip install diagrams matplotlib pillow

Run:
    python docs/architecture_diagram.py
Output:
    docs/architecture_diagram.png
"""

import os
import sys

# ─── Try diagrams library first (preferred) ──────────────────────────────────
try:
    from diagrams import Diagram, Cluster, Edge
    from diagrams.aws.compute import Lambda
    from diagrams.aws.database import Dynamodb
    from diagrams.aws.storage import S3
    from diagrams.aws.ml import Sagemaker
    from diagrams.aws.engagement import Connect
    from diagrams.aws.management import Cloudwatch, Cloudformation
    from diagrams.aws.security import IAM
    from diagrams.aws.integration import SQS
    from diagrams.aws.network import CloudFront
    from diagrams.aws.general import User
    HAS_DIAGRAMS = True
except ImportError:
    HAS_DIAGRAMS = False

# ─── Always generate matplotlib version (no extra deps beyond stdlib) ─────────
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import matplotlib.patheffects as pe


# ═════════════════════════════════════════════════════════════════════════════
# AWS Brand Colors
# ═════════════════════════════════════════════════════════════════════════════
AWS_ORANGE      = "#FF9900"
AWS_DARK        = "#232F3E"
AWS_BLUE        = "#1A73E8"
LAMBDA_ORANGE   = "#FF9900"
BEDROCK_PURPLE  = "#9B59B6"
CONNECT_PINK    = "#E91E8C"
DYNAMO_BLUE     = "#4053D6"
S3_GREEN        = "#3F8624"
POLLY_TEAL      = "#01A88D"
TRANSCRIBE_BLUE = "#1A9C3E"
CLOUDWATCH_RED  = "#E05243"
IAM_RED         = "#DD344C"
SQS_ORANGE      = "#FF4F00"
CFN_BLUE        = "#1266F1"
COGNITO_RED     = "#C7131F"
STEP_PINK       = "#C7131F"

BOX_ALPHA   = 0.12
ARROW_COLOR = "#2C3E50"
FLOW_COLOR  = "#E67E22"


def draw_service_box(ax, x, y, w, h, color, label, sublabel="", icon_char="⬡",
                     fontsize=7.5, radius=0.15):
    """Draws a rounded AWS service box with icon, label and sublabel."""
    box = FancyBboxPatch(
        (x - w/2, y - h/2), w, h,
        boxstyle=f"round,pad=0.02,rounding_size={radius}",
        linewidth=1.8, edgecolor=color,
        facecolor=color, alpha=BOX_ALPHA + 0.05,
        zorder=3
    )
    ax.add_patch(box)
    # Colored icon band at top
    band = FancyBboxPatch(
        (x - w/2, y + h/2 - 0.28), w, 0.28,
        boxstyle=f"round,pad=0.01,rounding_size=0.05",
        linewidth=0, facecolor=color, alpha=0.85, zorder=4
    )
    ax.add_patch(band)
    ax.text(x, y + h/2 - 0.14, icon_char, ha="center", va="center",
            fontsize=11, color="white", fontweight="bold", zorder=5)
    ax.text(x, y - 0.05, label, ha="center", va="center",
            fontsize=fontsize, fontweight="bold", color=AWS_DARK, zorder=5,
            wrap=True)
    if sublabel:
        ax.text(x, y - 0.28, sublabel, ha="center", va="center",
                fontsize=6.0, color="#555555", style="italic", zorder=5)


def draw_cluster(ax, x, y, w, h, color, label, linestyle="--"):
    """Draws a dashed cluster boundary box."""
    rect = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.05,rounding_size=0.2",
        linewidth=1.5, edgecolor=color, facecolor=color,
        alpha=0.04, linestyle=linestyle, zorder=1
    )
    ax.add_patch(rect)
    ax.text(x + 0.15, y + h - 0.18, label, ha="left", va="top",
            fontsize=8, fontweight="bold", color=color, zorder=2)


def draw_arrow(ax, x1, y1, x2, y2, label="", color=ARROW_COLOR,
               lw=1.5, style="->", circle_num=None):
    """Draws a labeled arrow between two points."""
    ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                arrowprops=dict(
                    arrowstyle=style,
                    color=color,
                    lw=lw,
                    connectionstyle="arc3,rad=0.05"
                ), zorder=6)
    if label:
        mx, my = (x1+x2)/2, (y1+y2)/2
        ax.text(mx, my + 0.08, label, ha="center", va="bottom",
                fontsize=5.5, color=color, zorder=7,
                bbox=dict(boxstyle="round,pad=0.1", fc="white", ec=color,
                          alpha=0.85, lw=0.6))
    if circle_num is not None:
        cx, cy = (x1+x2)/2, (y1+y2)/2
        circ = plt.Circle((cx, cy), 0.13, color=FLOW_COLOR,
                           zorder=8, linewidth=1.2, fill=True)
        ax.add_patch(circ)
        ax.text(cx, cy, str(circle_num), ha="center", va="center",
                fontsize=7, fontweight="bold", color="white", zorder=9)


def generate_diagram():
    fig, ax = plt.subplots(1, 1, figsize=(20, 13))
    ax.set_xlim(0, 20)
    ax.set_ylim(0, 13)
    ax.axis("off")

    # ── AWS Cloud background ──────────────────────────────────────────────────
    aws_bg = FancyBboxPatch((0.2, 0.3), 19.6, 12.4,
                            boxstyle="round,pad=0.1,rounding_size=0.3",
                            linewidth=2, edgecolor=AWS_DARK,
                            facecolor="#F8F8F8", alpha=1.0, zorder=0)
    ax.add_patch(aws_bg)
    # AWS Logo area
    aws_logo = FancyBboxPatch((0.3, 12.2), 1.5, 0.45,
                              boxstyle="round,pad=0.05",
                              linewidth=0, facecolor=AWS_DARK, alpha=1, zorder=2)
    ax.add_patch(aws_logo)
    ax.text(1.05, 12.42, "aws", ha="center", va="center",
            fontsize=11, fontweight="bold", color="white", zorder=3)
    ax.text(10, 12.78, "AI Voice IVR Platform — AWS Cloud Architecture",
            ha="center", va="center", fontsize=13, fontweight="bold",
            color=AWS_DARK, zorder=3)

    # ── Customer AWS Account cluster ──────────────────────────────────────────
    draw_cluster(ax, 0.4, 0.5, 12.8, 11.5, "#1A73E8", "Customer AWS Account")

    # ── Authentication sub-cluster ───────────────────────────────────────────
    draw_cluster(ax, 0.6, 9.0, 4.2, 2.5, "#9B59B6", "Authentication", "-.")

    # ── Step Functions workflow cluster ──────────────────────────────────────
    draw_cluster(ax, 6.8, 7.0, 6.0, 4.5, CONNECT_PINK, "AWS Step Functions Workflow")

    # ── AWS Managed Account cluster ──────────────────────────────────────────
    draw_cluster(ax, 13.6, 0.5, 6.2, 11.5, "#E67E22", "AWS Managed Account")

    # ══════════════════════════════════════════════════════════════════════════
    # SERVICE BOXES — Customer Account
    # ══════════════════════════════════════════════════════════════════════════

    # User (bottom left)
    ax.text(1.3, 1.4, "👤", ha="center", va="center", fontsize=22, zorder=5)
    ax.text(1.3, 0.95, "User / Caller", ha="center", va="center",
            fontsize=7.5, fontweight="bold", color=AWS_DARK, zorder=5)

    # Amazon Cognito
    draw_service_box(ax, 1.8, 10.5, 1.7, 1.0, COGNITO_RED,
                     "Amazon\nCognito", "Auth", "🔐", fontsize=7)

    # OpenID Connect
    draw_service_box(ax, 3.8, 10.5, 1.7, 1.0, "#7D3C98",
                     "OpenID\nConnect", "Federation", "🔑", fontsize=7)

    # Amazon Connect (Telephony PBX)
    draw_service_box(ax, 3.5, 7.8, 1.8, 1.1, CONNECT_PINK,
                     "Amazon\nConnect", "Telephony PBX", "📞", fontsize=7)

    # AWS AppSync → replaced by Amazon Connect flow
    draw_service_box(ax, 3.5, 6.1, 1.8, 1.0, "#1A9C3E",
                     "Amazon\nTranscribe", "ASR", "🎙️", fontsize=7)

    # AWS Lambda - Orchestrator
    draw_service_box(ax, 6.0, 7.8, 1.8, 1.1, LAMBDA_ORANGE,
                     "AWS Lambda", "Bot Orchestrator", "λ", fontsize=7)

    # AWS Lambda - inside Step Functions
    draw_service_box(ax, 8.0, 10.0, 1.8, 1.1, LAMBDA_ORANGE,
                     "AWS Lambda", "LLM Handler", "λ", fontsize=7)

    # AWS CloudFormation - inside Step Functions
    draw_service_box(ax, 10.5, 8.5, 1.8, 1.0, CFN_BLUE,
                     "AWS\nCloudFormation", "IaC", "📋", fontsize=7)

    # Amazon Bedrock - Claude
    draw_service_box(ax, 8.0, 8.0, 1.8, 1.1, BEDROCK_PURPLE,
                     "Amazon\nBedrock", "Claude 3", "🤖", fontsize=7)

    # Amazon Bedrock KB (RAG)
    draw_service_box(ax, 10.5, 10.0, 1.8, 1.0, "#8E44AD",
                     "Bedrock KB\n(RAG)", "Knowledge Base", "📚", fontsize=7)

    # Amazon Polly (TTS)
    draw_service_box(ax, 6.0, 6.1, 1.8, 1.0, POLLY_TEAL,
                     "Amazon\nPolly", "TTS", "🔊", fontsize=7)

    # Amazon DynamoDB
    draw_service_box(ax, 8.5, 5.0, 1.8, 1.0, DYNAMO_BLUE,
                     "Amazon\nDynamoDB", "Sessions/Tickets", "🗄️", fontsize=7)

    # Amazon S3
    draw_service_box(ax, 6.0, 3.8, 1.8, 1.0, S3_GREEN,
                     "Amazon S3", "Audio/KB Docs", "🪣", fontsize=7)

    # Amazon SQS
    draw_service_box(ax, 4.0, 3.8, 1.7, 1.0, SQS_ORANGE,
                     "Amazon SQS", "Processing Queue", "📨", fontsize=7)

    # Amazon CloudFront
    draw_service_box(ax, 2.2, 3.8, 1.7, 1.0, "#1266F1",
                     "Amazon\nCloudFront", "CDN", "🌐", fontsize=7)

    # Amazon CloudWatch
    draw_service_box(ax, 4.0, 5.6, 1.7, 1.0, CLOUDWATCH_RED,
                     "Amazon\nCloudWatch", "Monitoring", "📊", fontsize=7)

    # AWS IAM
    draw_service_box(ax, 2.2, 5.6, 1.7, 1.0, IAM_RED,
                     "AWS IAM", "Least Privilege", "🛡️", fontsize=7)

    # ══════════════════════════════════════════════════════════════════════════
    # SERVICE BOXES — AWS Managed Account
    # ══════════════════════════════════════════════════════════════════════════

    # S3 Replication
    draw_service_box(ax, 15.0, 10.5, 2.0, 1.0, S3_GREEN,
                     "S3 Replication", "Component Template", "🪣", fontsize=7)

    # DynamoDB Replication
    draw_service_box(ax, 17.5, 10.5, 2.0, 1.0, DYNAMO_BLUE,
                     "DynamoDB\nReplication", "Component Template", "🗄️", fontsize=7)

    # Amazon S3 (managed)
    draw_service_box(ax, 15.0, 8.5, 2.0, 1.1, S3_GREEN,
                     "Amazon S3", "Model Artifacts", "🪣", fontsize=7)

    # ECR Replication
    draw_service_box(ax, 17.5, 8.5, 2.0, 1.0, "#E74C3C",
                     "ECR Replication", "Component Template", "📦", fontsize=7)

    # Amazon ECR
    draw_service_box(ax, 15.0, 6.5, 2.0, 1.1, "#E74C3C",
                     "Amazon ECR", "Docker Images", "🐳", fontsize=7)

    # ECR Docker Image
    draw_service_box(ax, 17.5, 6.5, 2.0, 1.0, "#C0392B",
                     "ECR Docker\nImage", "Container Registry", "🐋", fontsize=7)

    # Lambda Layers (managed)
    draw_service_box(ax, 15.0, 4.5, 2.0, 1.0, LAMBDA_ORANGE,
                     "Lambda Layers", "Shared Utilities", "λ", fontsize=7)

    # Bedrock Models
    draw_service_box(ax, 17.5, 4.5, 2.0, 1.0, BEDROCK_PURPLE,
                     "Bedrock Models", "Foundation Models", "🤖", fontsize=7)

    # ══════════════════════════════════════════════════════════════════════════
    # NUMBERED FLOW ARROWS
    # ══════════════════════════════════════════════════════════════════════════

    # 1 — User → CloudFront
    draw_arrow(ax, 1.3, 1.65, 2.2, 3.3, circle_num=1,
               color=FLOW_COLOR, lw=2.0)

    # 2 — Cognito Auth → Connect
    draw_arrow(ax, 2.7, 10.5, 3.5, 8.4, circle_num=2,
               color="#9B59B6", lw=1.8)

    # 3 — User → Connect (call)
    draw_arrow(ax, 1.3, 1.65, 3.5, 7.25, circle_num=3,
               color=CONNECT_PINK, lw=2.0)

    # 4 — Connect → Lambda Orchestrator
    draw_arrow(ax, 4.4, 7.8, 5.1, 7.8, circle_num=4,
               color=LAMBDA_ORANGE, lw=2.0)

    # 5 — Orchestrator → Step Functions (LLM Lambda)
    draw_arrow(ax, 6.9, 7.8, 7.1, 9.5, circle_num=5,
               color=CONNECT_PINK, lw=2.0)

    # 6 — S3 Managed → CloudFormation
    draw_arrow(ax, 14.0, 8.5, 11.4, 8.5, circle_num=6,
               color=S3_GREEN, lw=1.8)

    # 7 — ECR → Lambda (container)
    draw_arrow(ax, 14.0, 6.5, 9.0, 7.55, circle_num=7,
               color="#E74C3C", lw=1.8)

    # 8 — Orchestrator → DynamoDB
    draw_arrow(ax, 6.9, 7.4, 7.6, 5.5, circle_num=8,
               color=DYNAMO_BLUE, lw=1.8)

    # Internal flows (no numbers)
    draw_arrow(ax, 4.4, 6.1, 5.1, 6.1, label="transcript", color=TRANSCRIBE_BLUE)
    draw_arrow(ax, 6.9, 6.1, 7.1, 7.55, label="audio URL", color=POLLY_TEAL)
    draw_arrow(ax, 8.9, 8.0, 9.6, 8.5, label="IaC deploy", color=CFN_BLUE, lw=1.2)
    draw_arrow(ax, 9.5, 10.0, 10.0, 9.9, label="RAG", color="#8E44AD", lw=1.2)
    draw_arrow(ax, 8.0, 7.45, 8.0, 5.5, label="session", color=DYNAMO_BLUE, lw=1.2)
    draw_arrow(ax, 6.9, 3.8, 7.6, 3.8, label="store audio", color=S3_GREEN, lw=1.2)
    draw_arrow(ax, 5.1, 3.8, 4.85, 3.8, label="queue", color=SQS_ORANGE, lw=1.2)
    draw_arrow(ax, 13.6, 8.5, 12.4, 8.5, label="templates", color=AWS_ORANGE,
               lw=1.5, style="<->")
    draw_arrow(ax, 16.0, 6.5, 12.4, 9.5, label="images", color="#E74C3C", lw=1.2)

    # IAM & CloudWatch to services
    ax.annotate("", xy=(5.0, 7.8), xytext=(3.1, 5.6),
                arrowprops=dict(arrowstyle="-", color=IAM_RED, lw=1.0,
                                linestyle="dotted"), zorder=5)
    ax.text(3.5, 6.8, "IAM Roles", fontsize=6, color=IAM_RED, rotation=45,
            style="italic", zorder=6)
    ax.annotate("", xy=(5.0, 6.5), xytext=(4.0, 5.1),
                arrowprops=dict(arrowstyle="-", color=CLOUDWATCH_RED, lw=1.0,
                                linestyle="dotted"), zorder=5)
    ax.text(4.1, 6.0, "Metrics", fontsize=6, color=CLOUDWATCH_RED,
            style="italic", zorder=6)

    # ══════════════════════════════════════════════════════════════════════════
    # LEGEND
    # ══════════════════════════════════════════════════════════════════════════
    legend_items = [
        (CONNECT_PINK,    "Amazon Connect (Telephony)"),
        (BEDROCK_PURPLE,  "Amazon Bedrock / Claude 3"),
        (TRANSCRIBE_BLUE, "Amazon Transcribe (ASR)"),
        (POLLY_TEAL,      "Amazon Polly (TTS)"),
        (DYNAMO_BLUE,     "Amazon DynamoDB"),
        (S3_GREEN,        "Amazon S3"),
        (LAMBDA_ORANGE,   "AWS Lambda"),
        (CFN_BLUE,        "AWS CloudFormation"),
        (CLOUDWATCH_RED,  "Amazon CloudWatch"),
        (IAM_RED,         "AWS IAM"),
    ]
    lx, ly = 0.5, 4.8
    ax.text(lx, ly + 0.3, "Legend", fontsize=8, fontweight="bold",
            color=AWS_DARK, zorder=10)
    for i, (color, label) in enumerate(legend_items):
        row = i % 5
        col = i // 5
        bx = lx + col * 1.55
        by = ly - row * 0.32
        rect = FancyBboxPatch((bx, by - 0.09), 0.22, 0.18,
                              boxstyle="round,pad=0.02",
                              linewidth=0, facecolor=color, alpha=0.85, zorder=10)
        ax.add_patch(rect)
        ax.text(bx + 0.28, by, label, ha="left", va="center",
                fontsize=6.2, color=AWS_DARK, zorder=10)

    # ══════════════════════════════════════════════════════════════════════════
    # FLOW STEPS LEGEND
    # ══════════════════════════════════════════════════════════════════════════
    steps = [
        "① Caller accesses via CloudFront/CDN",
        "② Cognito authenticates caller identity",
        "③ Call enters Amazon Connect (PSTN/SIP)",
        "④ Connect invokes Lambda Orchestrator",
        "⑤ Orchestrator triggers Step Functions",
        "⑥ S3/Templates fed to CloudFormation",
        "⑦ ECR container image loaded to Lambda",
        "⑧ Session state written to DynamoDB",
    ]
    sx, sy = 13.7, 4.2
    ax.text(sx, sy + 0.3, "Call Flow Steps", fontsize=8,
            fontweight="bold", color=FLOW_COLOR, zorder=10)
    for i, step in enumerate(steps):
        ax.text(sx, sy - i * 0.32, step, ha="left", va="center",
                fontsize=6.5, color=AWS_DARK, zorder=10)

    # ══════════════════════════════════════════════════════════════════════════
    # TITLE FOOTER
    # ══════════════════════════════════════════════════════════════════════════
    ax.text(10, 0.55,
            "AI Voice IVR Platform  |  ARM EDUCATIONS (OPC) PRIVATE LIMITED  "
            "|  AWS Well-Architected  |  Python / Lambda / Bedrock Claude 3",
            ha="center", va="center", fontsize=7, color="#666666",
            style="italic", zorder=10)

    plt.tight_layout(pad=0.3)
    out_path = os.path.join(os.path.dirname(__file__), "architecture_diagram.png")
    plt.savefig(out_path, dpi=180, bbox_inches="tight",
                facecolor="#F8F8F8", edgecolor="none")
    plt.close()
    print(f"✓ Architecture diagram saved: {out_path}")
    return out_path


if __name__ == "__main__":
    generate_diagram()
