import sys
import os
import random
import datetime
import asyncio
import time
from collections import defaultdict
import discord
from discord.ext import commands

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True
intents.moderation = True

bot = commands.Bot(command_prefix="-", intents=intents)

OWNER_ID = 1564506572175048776
SPECIAL_USER_ID = 1518280913933570079
protected_role_id = 1546564388813807778
protected_user_ids = set()

try:
    with open("saves.txt", "r") as file:
        NEGRO = file.read().splitlines()
except FileNotFoundError:
    NEGRO = []

BLACKLISTED_WORDS = set(NEGRO)
EXCLUDED_USERS = set()      
DISABLED_CHANNELS = set()
calibrated_channels = {}
chances = {}
user_warnings = {}

stats_data = {
    "protected_role_blocks": 0,
    "protected_user_blocks": 0,
    "mass_ban_triggers": 0,
    "antinuke_triggers": 0,
    "mass_ping_triggers": 0,
    "mass_channel_triggers": 0,
    "actions_taken": 0,
}

ban_tracker = defaultdict(list)
deletion_tracker = defaultdict(list)
ping_tracker = defaultdict(list)
channel_creation_tracker = defaultdict(list)

def save_blacklist():
    try:
        with open("saves.txt", "w") as file:
            for word in BLACKLISTED_WORDS:
                file.write(f"{word}\n")
    except Exception as e:
        print(f"Error saving blacklist: {e}")

def has_special_permissions(ctx_or_member):
    member = ctx_or_member.author if isinstance(ctx_or_member, commands.Context) else ctx_or_member
    if member.id in (SPECIAL_USER_ID, OWNER_ID):
        return True
    if isinstance(ctx_or_member, commands.Context):
        perms = ctx_or_member.channel.permissions_for(member)
        return perms.administrator or member.guild_permissions.administrator
    return member.guild_permissions.administrator

@bot.event
async def on_ready():
    print(f"Logged in as {bot.user.name} ({bot.user.id})")

# --- Security Listeners ---
@bot.event
async def on_member_update(before, after):
    if protected_role_id != 0:
        added_roles = [role for role in after.roles if role not in before.roles]
        for role in added_roles:
            if role.id == protected_role_id:
                try:
                    async for entry in after.guild.audit_logs(limit=3, action=discord.AuditLogAction.member_role_update):
                        if entry.target.id == after.id:
                            await after.remove_roles(role, reason="Security: Unauthorized assignment of protected role.")
                            stats_data["protected_role_blocks"] += 1
                            stats_data["actions_taken"] += 1
                            break
                except Exception:
                    await after.remove_roles(role, reason="Security: Protected role safety removal.")
                    stats_data["protected_role_blocks"] += 1
                    stats_data["actions_taken"] += 1

    if after.id in protected_user_ids:
        if before.timed_out_until != after.timed_out_until and after.timed_out_until is not None:
            try:
                async for entry in after.guild.audit_logs(limit=3, action=discord.AuditLogAction.member_update):
                    if entry.target.id == after.id and entry.user.id != OWNER_ID:
                        await after.timeout(None, reason="Security: Protected user cannot be timed out.")
                        stats_data["protected_user_blocks"] += 1
                        stats_data["actions_taken"] += 1
                        break
            except Exception as e:
                print(f"Failed to remove timeout from protected user: {e}")

@bot.event
async def on_member_remove(member):
    if member.id in protected_user_ids:
        try:
            async for entry in member.guild.audit_logs(limit=1, action=discord.AuditLogAction.kick):
                if entry.target.id == member.id and entry.user.id != OWNER_ID:
                    stats_data["protected_user_blocks"] += 1
                    stats_data["actions_taken"] += 1
                    break
        except Exception as e:
            print(f"Error checking kick logs for protected user: {e}")

@bot.event
async def on_member_ban(guild, user):
    try:
        async for entry in guild.audit_logs(limit=1, action=discord.AuditLogAction.ban):
            if entry.target.id == user.id:
                banner = entry.user
                if banner.bot and banner.id == bot.user.id:
                    return

                if user.id in protected_user_ids and banner.id != OWNER_ID:
                    await guild.unban(user, reason="Security: Protected user cannot be banned.")
                    stats_data["protected_user_blocks"] += 1
                    stats_data["actions_taken"] += 1
                    return

                now = time.time()
                ban_tracker[banner.id] = [t for t in ban_tracker[banner.id] if now - t < 5]
                ban_tracker[banner.id].append(now)

                if len(ban_tracker[banner.id]) >= 3:
                    stats_data["mass_ban_triggers"] += 1
                    stats_data["actions_taken"] += 1
                    member = guild.get_member(banner.id)
                    if member:
                        await guild.ban(member, reason="Anti-Nuke: Detected mass ban wave.")
                        ban_tracker[banner.id].clear()
    except Exception as e:
        print(f"Error in mass ban listener: {e}")

@bot.event
async def on_guild_channel_delete(channel):
    try:
        async for entry in channel.guild.audit_logs(limit=1, action=discord.AuditLogAction.channel_delete):
            actor = entry.user
            if actor.bot and actor.id == bot.user.id:
                return

            now = time.time()
            deletion_tracker[actor.id] = [t for t in deletion_tracker[actor.id] if now - t < 5]
            deletion_tracker[actor.id].append(now)

            if len(deletion_tracker[actor.id]) >= 3:
                stats_data["antinuke_triggers"] += 1
                stats_data["actions_taken"] += 1
                member = channel.guild.get_member(actor.id)
                if member:
                    await channel.guild.ban(member, reason="Anti-Nuke: Detected mass channel deletion.")
                    deletion_tracker[actor.id].clear()
    except Exception as e:
        print(f"Error in anti-nuke channel listener: {e}")

@bot.event
async def on_guild_channel_create(channel):
    try:
        async for entry in channel.guild.audit_logs(limit=1, action=discord.AuditLogAction.channel_create):
            actor = entry.user
            if actor.bot or actor.id == bot.id or actor.guild_permissions.administrator:
                return

            now = time.time()
            channel_creation_tracker[actor.id] = [t for t in channel_creation_tracker[actor.id] if now - t < 5]
            channel_creation_tracker[actor.id].append(now)

            if len(channel_creation_tracker[actor.id]) >= 3:
                stats_data["mass_channel_triggers"] += 1
                stats_data["actions_taken"] += 1
                member = channel.guild.get_member(actor.id)
                if member:
                    await channel.guild.ban(member, reason="Anti-Nuke: Detected mass channel creation.")
                    channel_creation_tracker[actor.id].clear()
    except Exception as e:
        print(f"Error in channel creation listener: {e}")

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or message.guild is None:
        return
    
    gid = message.guild.id

    if message.content.startswith("!calibratepoop"):
        if not has_special_permissions(message):
            await message.channel.send("You do not have permission to use this command.")
            return

        target_channel = message.channel
        if message.channel_mentions:
            target_channel = message.channel_mentions[0]
        else:
            parts = message.content.split()
            if len(parts) > 1 and parts[1].isdigit():
                found_chan = message.guild.get_channel(int(parts[1]))
                if found_chan:
                    target_channel = found_chan

        calibrated_channels[gid] = target_channel.id
        await message.channel.send(f"Channel calibrated successfully! Messages will be sourced from {target_channel.mention}.")
        return

    if message.content.startswith("!chancepoop"):
        parts = message.content.split()
        if len(parts) > 1 and parts[1].isdigit() and int(parts[1]) > 0:
            chances[gid] = int(parts[1])
            await message.channel.send(f"Chance set to 1 in {chances[gid]}!")
        return

    if message.content.startswith("!warn"):
        if message.mentions:
            target = message.mentions[0]
            can_warn = has_special_permissions(message) or (message.author.top_role > target.top_role)
            
            if can_warn:
                key = (gid, target.id)
                user_warnings[key] = user_warnings.get(key, 0) + 1
                num = user_warnings[key]
                suffix = "th" if 11 <= num % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(num % 10, "th")
                
                warn_text = f"{target.mention} has been warned. This is their {num}{suffix} warning."
                await message.channel.send(warn_text)
            else:
                await message.channel.send("You must have a higher role than the user to warn them!")
        return

    # Check mass ping detection
    if message.mention_everyone:
        if not message.author.guild_permissions.administrator:
            now = time.time()
            ping_tracker[message.author.id] = [t for t in ping_tracker[message.author.id] if now - t < 15]
            ping_tracker[message.author.id].append(now)

            try:
                await message.delete()
            except Exception:
                pass

            if len(ping_tracker[message.author.id]) >= 3:
                stats_data["mass_ping_triggers"] += 1
                stats_data["actions_taken"] += 1
                try:
                    await message.guild.ban(message.author, reason="Anti-Nuke: Detected mass ping spam.")
                    ping_tracker[message.author.id].clear()
                except Exception as e:
                    print(f"Failed to ban mass pinger: {e}")
            else:
                try:
                    await message.channel.send(f"{message.author.mention}, mass pinging @everyone or @here is prohibited.", delete_after=5)
                except Exception:
                    pass
            return

    current_chance = chances.get(gid, 5)
    if random.randint(1, current_chance) == 1 and gid in calibrated_channels:
        chan = message.guild.get_channel(calibrated_channels[gid]) or bot.get_channel(calibrated_channels[gid])
        if chan:
            try:
                msgs = [m async for m in chan.history(limit=100)]
                if msgs:
                    chosen = random.choice(msgs)
                    content_parts = [chosen.content] if chosen.content else []
                    for att in chosen.attachments:
                        content_parts.append(att.url)
                    for emb in chosen.embeds:
                        if emb.url:
                            content_parts.append(emb.url)

                    copied_content = "\n".join(content_parts) if content_parts else chosen.jump_url
                    quoted_text = f'"{message.content}"\n{copied_content}' if message.content else f'"{copied_content}"'
                    
                    await message.channel.send(quoted_text)
                    return
            except:
                pass

    if message.channel.id in DISABLED_CHANNELS or message.author.id in EXCLUDED_USERS:
        if message.reference and message.reference.message_id:
            try:
                referenced_msg = await message.channel.fetch_message(message.reference.message_id)
                if referenced_msg.webhook_id:
                    matched_member = discord.utils.get(message.guild.members, display_name=referenced_msg.author.name)
                    if matched_member and matched_member.id != message.author.id:
                        await message.channel.send(
                            f"<@{matched_member.id}>",
                            allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
                            delete_after=0.1
                        )
            except Exception:
                pass
        await bot.process_commands(message)
        return
    
    has_attachment = len(message.attachments) > 0
    has_embed_media = any(embed.image or embed.video or embed.thumbnail for embed in message.embeds)
    content_lower = message.content.lower()
    contains_blacklisted_word = any(word in content_lower for word in BLACKLISTED_WORDS)

    if has_attachment or has_embed_media or contains_blacklisted_word:
        try:
            reply_prefix = ""
            if message.reference and message.reference.message_id:
                try:
                    referenced_msg = await message.channel.fetch_message(message.reference.message_id)
                    target_user = referenced_msg.author
                    
                    if referenced_msg.webhook_id:
                        matched_member = discord.utils.get(message.guild.members, display_name=referenced_msg.author.name)
                        if matched_member:
                            target_user = matched_member

                    msg_url = f"https://discord.com/channels/{message.guild.id}/{message.channel.id}/{referenced_msg.id}"
                    reply_prefix = f"-# Replying to <@{target_user.id}> ([Jump to Message]({msg_url}))\n"
                except Exception:
                    pass

            files_to_send = [await attachment.to_file() for attachment in message.attachments]
            content_to_send = f"{reply_prefix}{message.content}".strip()
            await message.delete()

            webhooks = await message.channel.webhooks()
            webhook = next((wh for wh in webhooks if wh.token), None)
            if not webhook:
                webhook = await message.channel.create_webhook(name="Relay Webhook")

            kwargs = {
                "username": message.author.display_name,
                "avatar_url": message.author.display_avatar.url,
                "allowed_mentions": discord.AllowedMentions(users=True, roles=False, everyone=False)
            }
            if content_to_send:
                kwargs["content"] = content_to_send
            if files_to_send:
                kwargs["files"] = files_to_send

            await webhook.send(**kwargs)
        except Exception as e:
            print(f"Error handling message: {e}")
    else:
        if message.reference and message.reference.message_id:
            try:
                referenced_msg = await message.channel.fetch_message(message.reference.message_id)
                if referenced_msg.webhook_id:
                    matched_member = discord.utils.get(message.guild.members, display_name=referenced_msg.author.name)
                    if matched_member and matched_member.id != message.author.id:
                        await message.channel.send(
                            f"<@{matched_member.id}>",
                            allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False),
                            delete_after=0.1
                        )
            except Exception:
                pass

    await bot.process_commands(message)

# --- Standard Moderation & Utility Commands ---

@bot.command(name="mute")
async def mute_user(ctx, member: discord.Member, minutes: int = None, *, reason: str = "No reason provided"):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return

    duration = datetime.timedelta(days=28) if minutes is None else datetime.timedelta(minutes=minutes)
    time_text = "indefinitely" if minutes is None else f"for {minutes} minutes"

    try:
        await member.timeout(duration, reason=reason)
        await ctx.send(f"Successfully muted {member.mention} {time_text}. Reason: {reason}")
    except Exception as e:
        await ctx.send(f"Failed to mute user: {e}")

@bot.command(name="unmute")
async def unmute_user(ctx, member: discord.Member):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return

    try:
        await member.timeout(None)
        await ctx.send(f"Successfully unmuted {member.mention}.")
    except Exception as e:
        await ctx.send(f"Failed to unmute user: {e}")

@bot.command(name="kick")
async def kick_user(ctx, member: discord.Member, *, reason: str = "No reason provided"):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    await member.kick(reason=reason)
    await ctx.send(f"Successfully kicked {member.mention}. Reason: {reason}")

@bot.command(name="ban")
async def ban_user(ctx, member: discord.Member, *, reason: str = "No reason provided"):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    await member.ban(reason=reason)
    await ctx.send(f"Successfully banned {member.mention}. Reason: {reason}")

@bot.command(name="reboot")
async def reboot_cmd(ctx):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    await ctx.send("Rebooting bot...")
    await bot.close()
    os.execv(sys.executable, [sys.executable] + sys.argv)

@bot.command(name="dchannel")
async def disable_channel(ctx):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    DISABLED_CHANNELS.add(ctx.channel.id)
    await ctx.send(f"Webhook filter has been disabled for {ctx.channel.mention}.")

@bot.command(name="echannel")
async def enable_channel(ctx):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    DISABLED_CHANNELS.discard(ctx.channel.id)
    await ctx.send(f"Webhook filter has been enabled for {ctx.channel.mention}.")

@bot.command(name="blockword")
async def add_word(ctx, *, word: str):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    word_lower = word.lower().strip()
    BLACKLISTED_WORDS.add(word_lower)
    save_blacklist()
    await ctx.send(f"Added '{word_lower}' to the blacklisted words.")

@bot.command(name="unblockword")
async def remove_word(ctx, *, word: str):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    word_lower = word.lower().strip()
    if word_lower in BLACKLISTED_WORDS:
        BLACKLISTED_WORDS.remove(word_lower)
        save_blacklist()
        await ctx.send(f"Removed '{word_lower}' from the blacklisted words.")
    else:
        await ctx.send(f"'{word_lower}' was not found in the blacklisted words.")

@bot.command(name="optout")
async def opt_out(ctx, member: discord.Member = None):
    target = member or ctx.author
    if target != ctx.author and not has_special_permissions(ctx):
        await ctx.send("You do not have permission to opt out other users.")
        return
    EXCLUDED_USERS.add(target.id)
    await ctx.send(f"{target.mention} has been excluded from the webhook filter.")

@bot.command(name="optin")
async def opt_in(ctx, member: discord.Member = None):
    target = member or ctx.author
    if target != ctx.author and not has_special_permissions(ctx):
        await ctx.send("You do not have permission to opt in other users.")
        return
    EXCLUDED_USERS.discard(target.id)
    await ctx.send(f"{target.mention} has been re-included in the webhook filter.")

# --- Purge Commands ---
@bot.command(name="purgeamount")
async def purge_amount(ctx, amount: int):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    if amount <= 0:
        await ctx.send("Please specify a number greater than 0.", delete_after=5)
        return

    await ctx.message.delete()
    deleted = await ctx.channel.purge(limit=amount)
    await ctx.send(f"Successfully deleted {len(deleted)} messages.", delete_after=5)

@bot.command(name="purgetime")
async def purge_time(ctx, minutes: int):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    if minutes <= 0:
        await ctx.send("Please specify a time greater than 0 minutes.", delete_after=5)
        return
    await ctx.message.delete()
    time_threshold = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=minutes)

    deleted = await ctx.channel.purge(limit=100, check=lambda m: m.created_at >= time_threshold)
    await ctx.send(f"Successfully deleted {len(deleted)} messages from the last {minutes} minutes.", delete_after=5)

# --- Role & User Protection Commands ---
@bot.command(name="protectrole")
async def protect_role(ctx, role: discord.Role):
    if ctx.author.id != OWNER_ID and not ctx.author.guild_permissions.administrator:
        await ctx.send("You are not authorized to use this command.", delete_after=5)
        return

    global protected_role_id
    protected_role_id = role.id
    await ctx.send(f"Role {role.name} is now protected against unauthorized assignment.", delete_after=10)

@bot.command(name="protectuser")
async def protect_user(ctx, member: discord.Member):
    if ctx.author.id != OWNER_ID and not ctx.author.guild_permissions.administrator:
        await ctx.send("You are not authorized to use this command.", delete_after=5)
        return

    if member.id in protected_user_ids:
        protected_user_ids.remove(member.id)
        await ctx.send(f"User {member.mention} is no longer protected.", delete_after=10)
    else:
        protected_user_ids.add(member.id)
        await ctx.send(f"User {member.mention} is now protected against timeouts, kicks, and bans.", delete_after=10)

@bot.command(name="nukechannel")
async def nuke_channel(ctx):
    if ctx.author.id != OWNER_ID and not ctx.author.guild_permissions.administrator:
        await ctx.send("You are not authorized to use this command.", delete_after=5)
        return

    channel = ctx.channel
    try:
        new_channel = await channel.clone(reason=f"Channel nuked by {ctx.author}")
        await channel.delete(reason=f"Channel nuked by {ctx.author}")
        await new_channel.send(f"Channel successfully nuked and recreated by {ctx.author.mention}.", delete_after=10)
    except Exception as e:
        await ctx.send(f"Failed to nuke channel: {e}", delete_after=5)

@bot.command(name="stats")
async def security_stats(ctx):
    if not has_special_permissions(ctx):
        await ctx.send("You do not have permission to use this command.")
        return
    embed = discord.Embed(
        title="Security & Protection Statistics",
        color=discord.Color.blue(),
        timestamp=datetime.datetime.now(datetime.timezone.utc),
    )
    embed.add_field(name="Protected Role Blocks", value=str(stats_data["protected_role_blocks"]), inline=False)
    embed.add_field(name="Protected User Blocks", value=str(stats_data["protected_user_blocks"]), inline=False)
    embed.add_field(name="Mass Ban Triggers", value=str(stats_data["mass_ban_triggers"]), inline=False)
    embed.add_field(name="Anti-Nuke Triggers (Deletions)", value=str(stats_data["antinuke_triggers"]), inline=False)
    embed.add_field(name="Mass Channel Creation Triggers", value=str(stats_data["mass_channel_triggers"]), inline=False)
    embed.add_field(name="Mass Ping Triggers", value=str(stats_data["mass_ping_triggers"]), inline=False)
    embed.add_field(name="Total Actions Taken", value=str(stats_data["actions_taken"]), inline=False)
    embed.set_footer(text=f"Requested by {ctx.author}")
    await ctx.send(embed=embed)

bot.remove_command("help")

@bot.command(name="help")
async def custom_help(ctx):
    help_text = (
        "**Available Commands:**\n"
        "`!warn @user` - Warns a user.\n"
        "`!mute @user [mins] [reason]` - Timeout a user.\n"
        "`!unmute @user` - Removes timeout from a user.\n"
        "`!kick @user [reason]` - Kicks a user.\n"
        "`!ban @user [reason]` - Bans a user.\n"
        "`!purgeamount [amount]` - Purges specified message count.\n"
        "`!purgetime [minutes]` - Purges messages from the last X minutes.\n"
        "`!blockword [word]` - Adds a word to the blacklist.\n"
        "`!unblockword [word]` - Removes a word from the blacklist.\n"
        "`!optin [@user]` - Re-enables the filter for a user.\n"
        "`!optout [@user]` - Excludes a user from the filter.\n"
        "`!protectrole @role` - Protects a role from manual assignments.\n"
        "`!protectuser @user` - Protects a user from bans/kicks/timeouts.\n"
        "`!nukechannel` - Recreates the current channel fresh.\n"
        "`!stats` - View security stats.\n"
        "`!reboot` - Restarts the bot."
    )
    await ctx.send(help_text)

bot.run("MTU4MzIxOTMzMzI4OTYwNzIyMQ.G7_uXg.W8fn4FIbGrjso_E7TlhUWlganHJOxW5Sqio5f0")
