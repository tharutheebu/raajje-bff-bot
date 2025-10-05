import sys
import logging
import json
import os
import random
from datetime import datetime
from collections import defaultdict, Counter
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# PYTHON 3.13 COMPATIBILITY FIX (temporary workaround)
if sys.version_info >= (3, 13):
    import telegram.ext._updater as updater_module
    original_init = updater_module.Updater.__init__
    
    def patched_init(self, *args, **kwargs):
        object.__setattr__(self, '_Updater__polling_cleanup_cb', None)
        original_init(self, *args, **kwargs)
    
    updater_module.Updater.__init__ = patched_init

from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
import openai

# ===== CONFIGURATION =====
TELEGRAM_TOKEN = os.getenv('TELEGRAM_TOKEN', '7032038870:AAHQfUPqWcAKQ3brpgAQcBfdv2PLhgNa40w')
openai.api_key = os.getenv('OPENAI_API_KEY', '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')
ADMIN_USER_IDS = [int(x) for x in os.getenv('ADMIN_USER_IDS', '').split(',') if x]

# Logging setup
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
    handlers=[
        logging.FileHandler('raajje_bot.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Rate limiting: {user_id: [timestamps]}
user_requests = defaultdict(list)
RATE_LIMIT = 5  # messages per minute

# Analytics storage
CONVERSATIONS_FILE = 'conversations.json'
ANALYTICS_FILE = 'analytics.json'


# ===== DATA PERSISTENCE =====
def load_json(filepath, default=None):
    """Load JSON file with fallback"""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default if default is not None else {}


def save_json(filepath, data):
    """Save JSON file atomically"""
    try:
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.error(f"Failed to save {filepath}: {e}")


def log_conversation(user_id, username, query, response, command_type='query'):
    """Log user interactions for analysis"""
    conversations = load_json(CONVERSATIONS_FILE, default=[])
    
    # Append new conversation
    conversations.append({
        'timestamp': datetime.now().isoformat(),
        'user_id': user_id,
        'username': username or 'anonymous',
        'type': command_type,
        'query': query,
        'response': response[:500],
    })
    
    # Keep last 1000 conversations (prevent file bloat)
    if len(conversations) > 1000:
        conversations = conversations[-1000:]
    
    save_json(CONVERSATIONS_FILE, conversations)
    update_analytics(user_id, command_type)


def update_analytics(user_id, command_type):
    """Update aggregate stats"""
    analytics = load_json(ANALYTICS_FILE, default={
        'total_queries': 0,
        'unique_users': [],
        'command_counts': {},
        'last_updated': None
    })
    
    analytics['total_queries'] += 1
    
    # Convert to set for deduplication
    unique_users = set(analytics.get('unique_users', []))
    unique_users.add(user_id)
    analytics['unique_users'] = list(unique_users)
    
    analytics['command_counts'][command_type] = analytics['command_counts'].get(command_type, 0) + 1
    analytics['last_updated'] = datetime.now().isoformat()
    
    save_json(ANALYTICS_FILE, analytics)


# ===== RATE LIMITING =====
def check_rate_limit(user_id: int) -> bool:
    """Allow max 5 messages per minute per user"""
    now = datetime.now().timestamp()
    user_requests[user_id] = [t for t in user_requests[user_id] if now - t < 60]
    
    if len(user_requests[user_id]) >= RATE_LIMIT:
        return False
    
    user_requests[user_id].append(now)
    return True


def is_admin(user_id: int) -> bool:
    """Check if user is admin"""
    return user_id in ADMIN_USER_IDS


# ===== COMMAND HANDLERS =====
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome = """🌅 *Hey loabi!* 💖

Welcome to your cheeky BFF—I'm here to decode those crushes, ghosted 'wyd?' texts, and family-approved flirts. No judgment, all glow-up!

*What I do:*
• ❤️ *Heart Hacks:* "He said 'Insha'Allah coffee'—vibe or vanish?"
• 🚩 *Red Flag Radar:* Spot the fakes before they fade.
• 💬 *Reply Magic:* Sassy comebacks that keep it halal & fun.

*Commands:*
/start - Get started with your BFF
/help - See what I can do
/tip - Daily dating wisdom
/roast [situation] - Get a classy comeback

Just DM me your drama or hit a command. What's brewing? ☕"""
    
    await update.message.reply_text(welcome, parse_mode='Markdown')
    logger.info(f"User {update.effective_user.id} (@{update.effective_user.username}) started bot")
    log_conversation(
        update.effective_user.id,
        update.effective_user.username,
        '/start',
        welcome,
        'start'
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = """*What This Bot Can Do* 💅

**For You:**
• Just message me your dating drama—I'll give you elegant, honest advice
• /tip - Get daily wisdom (random from my collection)
• /roast [situation] - Need a classy comeback? I got you

**Examples:**
• "He takes forever to text back, is he interested?"
• "Red flags I should watch for?"
• "/roast he cancelled plans again"

**The Vibe:**
I'm your sophisticated friend who's been through it. Expect directness, wit, and zero tolerance for nonsense. I won't baby you, but I'll always have your back.

**Limits:**
Max 5 messages per minute (quality over spam, love)

_Not therapy. Just real talk between friends._"""
    
    await update.message.reply_text(help_text, parse_mode='Markdown')
    log_conversation(
        update.effective_user.id,
        update.effective_user.username,
        '/help',
        help_text,
        'help'
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username
    
    # Rate limiting
    if not check_rate_limit(user_id):
        await update.message.reply_text(
            "Hold on, love. Take a breath. I'll be here when you're ready to talk calmly."
        )
        return
    
    user_query = update.message.text
    logger.info(f"Query from {user_id} (@{username}): {user_query[:100]}")
    
    # Elegant & Sassy prompt
    prompt = f"""You are Raajje BFF, an elegant and sophisticated friend giving dating advice to Maldivian women. Your personality:

**TONE:**
- Confident, witty, sharp—never cutesy or cringy
- Elegant but real—think wine with your girls, not teenagers giggling
- Empowering and direct—you call out BS but with class
- Warm but no-nonsense—you care, but you won't coddle

**CULTURAL CONTEXT (use naturally, don't force):**
- Maldivian dating culture: family expectations, modest boundaries, halal relationships
- Male' social scene: cafes, friend groups, navigating small communities
- Mix of tradition & modernity: respecting family while having agency
- Sprinkle Dhivehi phrases only if natural (baeh/ok, kiyaa/said, ekaku/wait, varah/very)

**STYLE:**
- Keep it under 150 words
- Be specific and actionable—no vague "follow your heart" nonsense
- End with a question that continues the conversation
- NO lagoon/beach/ocean metaphors (this isn't a tourism ad)
- NO excessive emojis or "sis" every sentence

**EXAMPLES OF YOUR VIBE:**
❌ "Girl, he's as unreliable as a dhoni in bad weather! 🌊"
✓ "If he wanted to, he would. Period. Stop making excuses for him."

❌ "You deserve someone who treats you like the island queen you are! 👑✨"
✓ "You deserve consistency, respect, and effort. Anything less is insulting."

User's situation: "{user_query}"

Give her elegant, sassy advice:"""
    
    try:
        response = openai.ChatCompletion.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=200,
            temperature=0.7
        )
        advice = response.choices[0].message.content
        await update.message.reply_text(advice)
        logger.info(f"Successful response to {user_id}")
        
        # Log the conversation
        log_conversation(user_id, username, user_query, advice, 'message')
        
    except Exception as e:
        logger.error(f"OpenAI error for {user_id}: {e}")
        fallback = "Connection's acting up—give me a sec and try again?"
        await update.message.reply_text(fallback)
        log_conversation(user_id, username, user_query, f"ERROR: {str(e)}", 'error')


async def daily_tip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Serve random tip from JSON file"""
    user_id = update.effective_user.id
    username = update.effective_user.username
    
    try:
        with open('daily_advice.json', 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        tips = list(data.get('advice', {}).values())
        if not tips:
            raise ValueError("No tips found")
        
        tip = random.choice(tips)
        response = f"*Today's truth:*\n\n{tip}\n\nThoughts?"
        await update.message.reply_text(response, parse_mode='Markdown')
        logger.info(f"Tip served to {user_id}")
        log_conversation(user_id, username, '/tip', tip, 'tip')
        
    except (FileNotFoundError, ValueError) as e:
        logger.warning(f"Tip error: {e}")
        fallback = "Tips are loading—DM me your question instead?"
        await update.message.reply_text(fallback)
        log_conversation(user_id, username, '/tip', f"ERROR: {str(e)}", 'error')


async def roast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Generate savage but classy comebacks"""
    user_id = update.effective_user.id
    username = update.effective_user.username
    
    if not check_rate_limit(user_id):
        await update.message.reply_text("Even savage comebacks need pacing. Try again in a minute.")
        return
    
    # Extract context from command
    context_text = update.message.text.replace('/roast', '').strip()
    if not context_text:
        await update.message.reply_text(
            "Give me context. What did he do?\n\n*Example:* /roast he cancelled last minute"
        )
        return
    
    prompt = f"""As Raajje BFF, create a SHARP, CLASSY comeback for this situation: "{context_text}"

Requirements:
- Sophisticated and cutting—not petty or childish
- Empowering, not mean for the sake of it
- Short (under 80 words)
- Make her feel powerful, not bitter
- End with 🔥

TONE EXAMPLES:
❌ "Haha tell him to go cry to his mom! 😂"
✓ "Tell him you're booked. Self-care doesn't reschedule. 🔥"

❌ "He's trash sis throw the whole man away!"
✓ "His effort expired. So did your interest. 🔥"

Generate the comeback:"""
    
    try:
        response = openai.ChatCompletion.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=120,
            temperature=0.85
        )
        comeback = response.choices[0].message.content
        await update.message.reply_text(comeback)
        logger.info(f"Roast delivered to {user_id}")
        log_conversation(user_id, username, f"/roast {context_text}", comeback, 'roast')
        
    except Exception as e:
        logger.error(f"Roast error for {user_id}: {e}")
        fallback = "Can't generate that right now—just block him yourself 💅"
        await update.message.reply_text(fallback)
        log_conversation(user_id, username, f"/roast {context_text}", f"ERROR: {str(e)}", 'error')


# ===== ADMIN COMMANDS =====
async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin: View detailed analytics"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Nice try. Admin only.")
        return
    
    analytics = load_json(ANALYTICS_FILE, default={
        'total_queries': 0,
        'unique_users': [],
        'command_counts': {}
    })
    
    conversations = load_json(CONVERSATIONS_FILE, default=[])
    
    # Recent activity (last 24h)
    recent = [c for c in conversations if (
        datetime.now() - datetime.fromisoformat(c['timestamp'])
    ).days < 1]
    
    stats_msg = f"""📊 *Admin Stats*

*Overall:*
• Total queries: {analytics['total_queries']}
• Unique users: {len(analytics['unique_users'])}
• Conversations logged: {len(conversations)}

*Last 24h:*
• Recent queries: {len(recent)}

*Command Usage:*
{chr(10).join(f"• {cmd}: {count}" for cmd, count in analytics.get('command_counts', {}).items())}

*Storage:*
• Conversations: {len(conversations)} entries
• Last updated: {analytics.get('last_updated', 'Never')[:19]}"""
    
    await update.message.reply_text(stats_msg, parse_mode='Markdown')


async def admin_export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin: Export conversation logs"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Admin only.")
        return
    
    try:
        # Send conversations file
        with open(CONVERSATIONS_FILE, 'rb') as f:
            await update.message.reply_document(
                document=f,
                filename=f"raajje_conversations_{datetime.now().strftime('%Y%m%d')}.json",
                caption="📦 Conversation logs exported"
            )
        
        # Send analytics file
        with open(ANALYTICS_FILE, 'rb') as f:
            await update.message.reply_document(
                document=f,
                filename=f"raajje_analytics_{datetime.now().strftime('%Y%m%d')}.json",
                caption="📊 Analytics exported"
            )
            
    except FileNotFoundError:
        await update.message.reply_text("No logs found yet. Start chatting with the bot first!")


async def admin_trends(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin: Analyze query patterns"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Admin only.")
        return
    
    conversations = load_json(CONVERSATIONS_FILE, default=[])
    
    if not conversations:
        await update.message.reply_text("No conversations to analyze yet.")
        return
    
    # Analyze recent queries
    recent_queries = [c['query'] for c in conversations[-50:] if c['type'] == 'message']
    
    # Simple keyword extraction
    keywords = []
    common_words = ['he', 'him', 'his', 'me', 'my', 'i', 'the', 'a', 'is', 'are', 'what', 'how', 'should', 'can', 'do', 'does', 'did']
    
    for query in recent_queries:
        words = query.lower().split()
        keywords.extend([w for w in words if len(w) > 3 and w not in common_words])
    
    top_keywords = Counter(keywords).most_common(10)
    
    trends_msg = f"""🔍 *Query Trends (Last 50)*

*Most Common Topics:*
{chr(10).join(f"• {word}: {count}x" for word, count in top_keywords) if top_keywords else "• Not enough data yet"}

*Recent Examples:*
{chr(10).join(f"• {q[:60]}..." for q in recent_queries[-5:]) if recent_queries else "• No queries yet"}

💡 *Use this to:*
• Refine AI prompts
• Create better daily tips
• Spot patterns in user needs"""
    
    await update.message.reply_text(trends_msg, parse_mode='Markdown')


# ===== ERROR HANDLER =====
async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Update {update} caused error {context.error}")


# ===== MAIN =====
def main():
    """Start the bot"""
    # Check if admin IDs are set
    if not ADMIN_USER_IDS:
        logger.warning("⚠️  No ADMIN_USER_IDS set! Admin commands won't work.")
        logger.warning("   Add your Telegram user ID to .env file")
    
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    
    # User commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("tip", daily_tip))
    app.add_handler(CommandHandler("roast", roast))
    
    # Admin commands
    app.add_handler(CommandHandler("stats", admin_stats))
    app.add_handler(CommandHandler("export", admin_export))
    app.add_handler(CommandHandler("trends", admin_trends))
    
    # Message handler
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Error handler
    app.add_error_handler(error_handler)
    
    logger.info("✨ Raajje BFF bot launching—elegant & sharp")
    logger.info(f"👑 Admin access: {len(ADMIN_USER_IDS)} user(s) authorized")
    
    # Use polling for local, webhook for Railway
    if os.getenv('RAILWAY_ENVIRONMENT'):
        # Railway deployment with webhook
        port = int(os.getenv('PORT', 8443))
        app.run_webhook(
            listen='0.0.0.0',
            port=port,
            url_path=TELEGRAM_TOKEN,
            webhook_url=f"{os.getenv('RAILWAY_PUBLIC_DOMAIN')}/{TELEGRAM_TOKEN}"
        )
    else:
        # Local development with polling
        app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == '__main__':
    main()
