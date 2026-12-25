const $ = (id) => document.getElementById(id);
const PLATFORMS = ["twitch", "kick"];
const LABELS = {twitch: "Twitch", kick: "Kick"};
const MAX_LISTED = 20;

const I18N = {
  en: {
    "page.title": "DropDeck · Dual-platform drop miner",
    "who.loading": "Loading…",
    "nav.label": "Page navigation",
    "nav.mine": "Mine board",
    "nav.inventory": "Inventory",
    "nav.accounts": "Accounts",
    "nav.diagnose": "Why isn't it progressing?",
    "nav.log": "Activity log",
    "nav.settings": "Settings & backup",
    "pill.twitch": "Twitch · Idle",
    "pill.kick": "Kick · Idle",
    "engine.none": "Engine —",
    "theme.toggle": "Toggle theme",
    "theme.toClassic": "Classic theme",
    "theme.toMacos": "macOS theme",
    "refresh": "Refresh",
    "quit": "Quit DropDeck",
    "mine.title": "Mine board",
    "mine.lede": "By default the pure-Python HttpEngine mines Twitch and Kick together without playing video, with independent timers and recovery per platform; heartbeat engines can be enabled in Settings. Switch to \"auto-run connected games\" or \"all games, connected first\" to skip watching campaigns one by one.",
    "mine.modeTitle": "Auto-run drops",
    "mine.switchMode": "Change mode",
    "mine.summaryTitle": "Today's summary",
    "mine.watchingTitle": "Watched campaigns",
    "mine.rewardsTitle": "Reward progress for watched campaigns",
    "mine.searchTwitch.placeholder": "Search Twitch games or campaigns…",
    "mine.searchTwitch.aria": "Search Twitch campaigns",
    "mine.searchKick.placeholder": "Search Kick games or campaigns…",
    "mine.searchKick.aria": "Search Kick campaigns",
    "mine.showAll": "Show all",
    "inventory.title": "Inventory",
    "inventory.lede": "Drop and claim status for each platform. Claim one reward or claim all ready rewards at once (campaigns set to \"never claim\" are skipped).",
    "inventory.claimAll": "Claim all ready",
    "accounts.title": "Accounts",
    "accounts.lede": "DropDeck never collects your password: clicking \"Sign in\" opens a normal Chrome window. Complete the Twitch / Kick sign-in yourself (including CAPTCHA and two-factor), and leave the window open until \"Sign-in saved\" appears. Cookies are stored only on this computer in <code>%APPDATA%\\dropdeck\\sessions</code> and are never uploaded.",
    "accounts.tip": "<b>Sign-in tips:</b> After signing in to Twitch, return to the DropDeck page and wait for credentials to be saved. For Kick, complete any verification normally. If sign-in gets stuck, click \"Refresh\" or restart DropDeck and try again.",
    "diagnose.title": "Why isn't it progressing?",
    "diagnose.lede": "These are the step-by-step health checks and recent errors. Follow the hints — no command line needed.",
    "diagnose.checks": "Check results",
    "diagnose.errors": "Recent errors",
    "diagnose.browser": "Browser status",
    "log.title": "Activity log",
    "log.lede": "Records why each channel was selected, paused, restarted or claimed; newest first.",
    "settings.title": "Settings & backup",
    "settings.lede": "Every change takes effect immediately and is saved in the local config file.",
    "settings.modeHeading": "Auto-run drops (connected games first)",
    "settings.modeHelp": "Order: <b>campaigns with a linked game account → manually watched campaigns → ending soon → closest to next reward</b>. To stop a campaign entirely in automatic modes, click \"Exclude\" on the Mine board; it goes to the exclusion list below. The × in \"Watchlist\" only removes an extra pin and does not stop automatic checks.",
    "settings.runMode": "Run mode",
    "settings.watchMode.manual": "Watchlist only (manual, default)",
    "settings.watchMode.connected": "Auto-run all drops for connected game accounts",
    "settings.watchMode.all": "Run all games, connected first",
    "settings.saveMode": "Save run mode",
    "settings.priorityHeading": "Preferred game order (top runs first)",
    "settings.priorityHelp": "Connected games run in this order; games not listed are ordered by \"ending soon\". Campaigns ending within a day are moved up automatically, or click \"Pin\" on the Mine board.",
    "settings.priorityPlaceholder": "Game or campaign name, e.g. Marvel Rivals",
    "settings.priorityAria": "Add preferred game",
    "settings.priorityAdd": "Add to priority",
    "settings.excludedHeading": "Excluded campaigns",
    "settings.watchlistHeading": "Watchlist",
    "settings.guardHeading": "Protection · schedule & time limit",
    "settings.guardEnabled": "Enable protection",
    "settings.quietStart": "Quiet hours start (e.g. 23:00, leave empty to disable)",
    "settings.empty": "Leave empty",
    "settings.quietEnd": "Quiet hours end (e.g. 07:00)",
    "settings.dailyLimit": "Daily watch limit (minutes, 0 = unlimited)",
    "settings.stopAllClaimed": "Stop when all watched campaigns are claimed",
    "settings.tabReload": "Refresh tabs every (minutes, 0 = off)",
    "settings.memoryLimit": "Reload tabs above memory limit (MiB, 0 = unlimited)",
    "settings.notifications": "Desktop notifications",
    "settings.claimsPolicy": "Claim policy",
    "settings.claims.ask": "Ask before claiming (recommended)",
    "settings.claims.auto": "Claim automatically when ready",
    "settings.claims.never": "Never claim automatically",
    "settings.theme": "Theme",
    "settings.theme.macos": "macOS clean (light)",
    "settings.theme.classic": "Classic (original dark)",
    "settings.language": "Language",
    "settings.language.en": "English",
    "settings.language.zh": "中文",
    "settings.engine": "Engine",
    "settings.engine.auto": "auto (recommended · pure Python, no Chrome)",
    "settings.engine.http": "http (pure Python)",
    "settings.engine.browser": "browser (Chrome fallback)",
    "settings.twitchHb": "Twitch low-memory heartbeat (no video; falls back to real playback on errors)",
    "settings.kickWs": "Kick video-free heartbeat (WebSocket, no video; falls back to real playback on errors)",
    "settings.save": "Save settings",
    "settings.advancedHeading": "Advanced: watch settings (usually unchanged)",
    "settings.healthTick": "Check interval (seconds)",
    "settings.progressVerify": "Progress check interval (seconds)",
    "settings.stallMinutes": "Stall threshold (minutes)",
    "settings.warmup": "Startup grace (seconds)",
    "settings.restartAttempts": "Restart attempts",
    "settings.challengeBackoff": "CAPTCHA cooldown (seconds)",
    "settings.unhealthyTicks": "Unhealthy tolerance count",
    "settings.hbGrace": "Heartbeat startup grace (minutes)",
    "settings.hbFallback": "Heartbeat no-progress fallback (minutes)",
    "settings.twitchEnabled": "Enable Twitch",
    "settings.kickEnabled": "Enable Kick",
    "settings.saveAdvanced": "Save advanced settings",
    "settings.backupHeading": "One-click backup & restore",
    "settings.backupHelp": "Backup includes config, database and sign-in credentials. It is saved only on this computer in <code>%APPDATA%\\dropdeck\\backups</code>; do not share it. Restart DropDeck after restoring.",
    "settings.backupNow": "Back up now",
    "settings.notifyTest": "Test notification",
    "settings.statusHeading": "Status",
    "mode.manual": "Watchlist only (manual)",
    "mode.connected": "Auto-run connected games",
    "mode.all": "All games, connected first",
    "duration.minutes": "{m} min",
    "duration.hours": "{h} h {m} min",
    "account.notSignedIn": "Not signed in",
    "account.notSignedInPlatform": "{platform} not signed in",
    "board.thisChannel": "This channel {elapsed} · {channel}",
    "board.idle": "Idle",
    "board.disabled": "Disabled",
    "board.disable": "Disable",
    "board.enable": "Enable",
    "chip.connected": "Connected",
    "chip.linkNeeded": "Link needed",
    "chip.endsSoon": "Ends soon · {h}h left",
    "chip.claimed": "Claimed",
    "chip.ready": "Ready",
    "chip.connect": "Link needed",
    "watched.empty": "{platform} has no watched campaigns yet — search below or click \"Show all\" to add.",
    "watched.more": "… and {n} more campaigns",
    "watched.allClaimed": "{name} · all claimed",
    "watched.pinAria": "Pin {name} first",
    "watched.pinTitle": "Run this game first",
    "watched.pin": "Pin",
    "watched.unwatchAria": "Unwatch {name}",
    "watched.excludeAria": "Exclude {name}",
    "browser.noMatch": "No {platform} campaigns match \"{query}\".",
    "browser.watch": "Watch",
    "browser.unwatch": "Unwatch",
    "browser.exclude": "Exclude",
    "browser.rewardsOne": "{n} reward",
    "browser.rewardsMany": "{n} rewards",
    "browser.countShown": "Showing {shown} of {total} (connected first) — type to narrow",
    "browser.countTotal": "{n} campaign(s) (connected first)",
    "browser.colCampaign": "Campaign / game",
    "browser.colRewards": "Rewards",
    "now.thisChannel": "this channel · {total} total",
    "now.waiting": "Waiting for a campaign that needs watch time",
    "now.state.Watching": "Watching",
    "now.state.Idle": "Idle",
    "now.state.Stopped": "Stopped",
    "now.state.Paused": "Paused",
    "now.state.Error": "Error",
    "rewards.empty": "Nothing is being mined on {platform}.<br>Pick a campaign above and click <b>Watch</b>, or enable an automatic mode in Settings.",
    "rewards.more": "Showing first {shown} of {total} rewards (connected first)",
    "rewards.colCampaign": "Campaign / reward",
    "rewards.colProgress": "Progress",
    "rewards.colStatus": "Status",
    "inventory.empty": "No claimed or watched rewards on {platform} yet.<br>Watch a campaign on the Mine board, or enable an automatic mode.",
    "inventory.colReward": "Reward",
    "inventory.colLeft": "Left",
    "inventory.linkAccount": "Link account",
    "inventory.claim": "Claim",
    "inventory.more": "Showing first {shown} of {total} rewards (ready, claimed, connected first)",
    "inventory.summary": "{total} total · {claimed} claimed · {ready} ready",
    "summary.watched": "Watched today",
    "summary.claimed": "Claimed today",
    "summary.errors": "Errors today",
    "summary.chromeMemory": "Chrome memory",
    "summary.notRunning": "Not running",
    "summary.claimedCount": "{n}",
    "summary.errorsCount": "{n}",
    "summary.pausedChip": "Paused: {reason}",
    "summary.pausedPill": "Paused · {reason}",
    "pause.quiet_hours": "Quiet hours",
    "pause.daily_limit": "Daily watch limit reached",
    "pause.all_done": "All watched campaigns claimed",
    "check.auth.ok": "Signed in",
    "check.auth.no": "Not signed in — sign in on the Accounts page",
    "check.enabled.ok": "Enabled",
    "check.enabled.no": "Disabled — enable it in Settings & backup",
    "check.watchlist.no": "No campaign needs watch time in the current mode — sign in, watch campaigns on the Mine board, or enable an automatic mode in Settings",
    "check.ready_claims": "{detail} — claim on the Inventory page",
    "check.paused": "Currently paused: {reason}",
    "diagnose.ok": "OK",
    "diagnose.attention": "Attention",
    "diagnose.overall": "Overall",
    "diagnose.problemsOne": "1 check needs attention",
    "diagnose.problems": "{n} checks need attention",
    "diagnose.allGood": "All good, watching your watchlist",
    "diagnose.noErrors": "No recent errors.",
    "diagnose.tabs": "Tabs",
    "diagnose.processes": "Chrome processes",
    "diagnose.memory": "Memory used",
    "diagnose.engine": "Engine",
    "log.empty": "Nothing yet.<br>Reasons for channel picks, pauses and claims appear here.",
    "accounts.waiting": "Waiting for browser sign-in…",
    "accounts.signInAgain": "Sign in again",
    "accounts.signIn": "Sign in",
    "accounts.signOut": "Sign out",
    "accounts.working": "Working",
    "accounts.opening": "Opening",
    "accounts.signingOut": "Signing out",
    "landing.connecting": "Working",
    "backup.restore": "Restore this backup",
    "backup.restoring": "Restoring",
    "backup.empty": "No backups yet. Click \"Back up now\" to save config, database and sign-in credentials.",
    "priority.upAria": "Move {name} up",
    "priority.downAria": "Move {name} down",
    "priority.removeAria": "Remove {name}",
    "priority.empty": "No custom order yet; using connected → ending soon.",
    "watchlist.hintManual": "Manual mode: this is every campaign that will be mined. Click × to unwatch and stop mining it.",
    "watchlist.hintAuto": "In automatic modes this is only an extra pin; campaigns are checked automatically even if not listed. Click × to remove the pin only; it still runs by mode. To stop a campaign entirely, click \"Exclude\" on the Mine board.",
    "watchlist.removeAria": "Remove pin {name}",
    "watchlist.removeTitle": "Remove from watchlist only; does not exclude",
    "watchlist.claimedSuffix": " · all claimed",
    "watchlist.emptyManual": "Watchlist is empty, so nothing will be mined.<br>Add campaigns on the Mine board, or enable an automatic mode.",
    "watchlist.emptyAuto": "No extra pins needed in automatic mode; you can pin priority campaigns here.",
    "excluded.restoreAria": "Restore {name}",
    "excluded.empty": "No campaigns excluded.",
    "settings.accountStatus": "Not signed in",
    "settings.disabled": "Disabled",
    "settings.platformWatch": "{platform} watch",
    "settings.engine.autoPlain": "auto (pure Python HttpEngine, no Chrome)",
    "settings.engine.autoHbBoth": "auto (pure Python · Twitch/Kick heartbeat, falls back on errors)",
    "settings.engine.autoHbTwitch": "auto (pure Python · Twitch heartbeat)",
    "settings.engine.autoHbKick": "auto (pure Python · Kick heartbeat)",
    "settings.rowMode": "Run mode",
    "settings.rowPriority": "Preferred games",
    "settings.rowPriorityDefault": "Ending soon first",
    "settings.rowEngine": "Engine",
    "settings.rowClaims": "Claim policy",
    "pill.idlePlatform": "{platform} · Idle",
    "pill.disconnected": "{platform} · Disconnected",
    "pill.livePlatform": "{platform} · {channel}",
    "engine.autoBoth": "Pure Python · both heartbeats",
    "engine.autoTwitch": "Pure Python · Twitch heartbeat",
    "engine.autoKick": "Pure Python · Kick heartbeat",
    "engine.autoHttp": "Pure Python · HttpEngine",
    "engine.mode": "Engine {mode}",
    "modeDesc.manual": "Current: watchlist only (manual) · {n} pinned campaign(s){priority}",
    "modeDesc.manualPriority": " · priority: {list}",
    "modeDesc.auto": "Current: {mode} · {connected} campaign(s) with a linked game account{priority}",
    "modeDesc.autoPriority": " · priority: {list}",
    "modeDesc.autoDefault": " · ending soon runs first",
    "ready.count": "{n} reward(s) ready to claim",
    "ready.none": "No rewards ready to claim",
    "ui.browseCollapse": "Collapse",
    "ui.showAll": "Show all",
    "notice.failed": "Action failed",
    "notice.done": "Done",
    "priority.enterName": "Enter a game or campaign name first",
    "confirm.restore": "Restore backup {name}? Current config, database and sign-in credentials will be overwritten. Restart DropDeck afterwards.",
    "confirm.quit": "Quit DropDeck completely? This closes Chrome tabs, stops mining and shuts down the dashboard.",
  },
  zh: {
    "page.title": "DropDeck · 双平台掉落挂机",
    "who.loading": "加载中…",
    "nav.label": "页面导航",
    "nav.mine": "挂机看板",
    "nav.inventory": "掉落仓库",
    "nav.accounts": "账号登录",
    "nav.diagnose": "为什么没在涨",
    "nav.log": "运行日志",
    "nav.settings": "设置与备份",
    "pill.twitch": "Twitch · 空闲",
    "pill.kick": "Kick · 空闲",
    "engine.none": "引擎 —",
    "theme.toggle": "切换主题",
    "theme.toClassic": "切换经典",
    "theme.toMacos": "切换 macOS",
    "refresh": "刷新数据",
    "quit": "退出 DropDeck",
    "mine.title": "挂机看板",
    "mine.lede": "默认用纯 Python HttpEngine 免播放同时跑 Twitch 与 Kick，两个平台独立计时长、独立恢复；也可在设置里开启心跳引擎。可切换「自动跑已连接游戏」或「跑全部游戏，已连接优先」，无需逐个关注活动。",
    "mine.modeTitle": "自动跑掉落",
    "mine.switchMode": "切换模式",
    "mine.summaryTitle": "今日小结",
    "mine.watchingTitle": "正在关注的活动",
    "mine.rewardsTitle": "关注活动的奖励进度",
    "mine.searchTwitch.placeholder": "搜索 Twitch 游戏或活动…",
    "mine.searchTwitch.aria": "搜索 Twitch 活动",
    "mine.searchKick.placeholder": "搜索 Kick 游戏或活动…",
    "mine.searchKick.aria": "搜索 Kick 活动",
    "mine.showAll": "显示全部",
    "inventory.title": "掉落仓库",
    "inventory.lede": "各平台的掉落与领取状态。可单个领取，也可一键领取所有已就绪的奖励（标记为「不领取」的活动会跳过）。",
    "inventory.claimAll": "一键领取全部",
    "accounts.title": "账号登录",
    "accounts.lede": "DropDeck 不会收集密码：点击「登录」后会打开一个普通的 Chrome 窗口，请自己完成 Twitch / Kick 登录（含人机验证与两步验证），留在窗口里直到提示「登录已保存」即可。Cookie 只保存在本机的 <code>%APPDATA%\\dropdeck\\sessions</code>，不会上传。",
    "accounts.tip": "<b>登录小提示：</b>Twitch 登录后请回到 DropDeck 页面等待凭据保存；Kick 若出现验证，按正常网页操作通过即可。若登录卡住，可先点「刷新数据」或重启 DropDeck 再试。",
    "diagnose.title": "为什么没在涨？",
    "diagnose.lede": "下面是逐项体检结果和最近异常，按提示处理即可；不需要查看命令行也能看懂。",
    "diagnose.checks": "体检结果",
    "diagnose.errors": "最近异常",
    "diagnose.browser": "浏览器状态",
    "log.title": "运行日志",
    "log.lede": "记录每次选频道、暂停、重启与领取的原因，最新的在最上面。",
    "settings.title": "设置与备份",
    "settings.lede": "所有改动立即生效并保存在本机配置文件中。",
    "settings.modeHeading": "自动跑掉落（已连接游戏优先）",
    "settings.modeHelp": "顺序：<b>已绑定游戏账号的活动 → 手动关注的活动 → 即将结束 → 最接近下一奖励</b>。自动模式下想彻底不跑某个活动，在「挂机看板」点「排除」，它会进入下方排除名单；「关注列表」里的 × 只是取消额外固定关注，不会阻止自动检查。",
    "settings.runMode": "运行模式",
    "settings.watchMode.manual": "仅关注列表（手动，默认）",
    "settings.watchMode.connected": "自动跑已连接游戏账号的所有掉落",
    "settings.watchMode.all": "跑全部游戏，已连接优先",
    "settings.saveMode": "保存运行模式",
    "settings.priorityHeading": "优先游戏顺序（排在最前先跑）",
    "settings.priorityHelp": "在已连接游戏里按此顺序跑；名单外的按「快结束优先」自动排。快到期的 1 天活动会自动提前，也可在「挂机看板」点「置顶」。",
    "settings.priorityPlaceholder": "输入游戏或活动名，如 Marvel Rivals",
    "settings.priorityAria": "添加优先游戏",
    "settings.priorityAdd": "加入优先",
    "settings.excludedHeading": "排除的活动",
    "settings.watchlistHeading": "关注列表",
    "settings.guardHeading": "人性化保护 · 定时与时长",
    "settings.guardEnabled": "启用保护",
    "settings.quietStart": "免打扰开始（如 23:00，留空关闭）",
    "settings.empty": "留空",
    "settings.quietEnd": "免打扰结束（如 07:00）",
    "settings.dailyLimit": "每日观看上限（分钟，0 = 不限）",
    "settings.stopAllClaimed": "关注活动全部领完自动停止",
    "settings.tabReload": "定时刷新标签（分钟，0 = 关闭）",
    "settings.memoryLimit": "内存上限触发刷新（MiB，0 = 不限）",
    "settings.notifications": "桌面通知",
    "settings.claimsPolicy": "领取策略",
    "settings.claims.ask": "询问后领取（推荐）",
    "settings.claims.auto": "就绪自动领取",
    "settings.claims.never": "不自动领取",
    "settings.theme": "界面主题",
    "settings.theme.macos": "macOS 清爽（浅色）",
    "settings.theme.classic": "经典（深色原样）",
    "settings.language": "界面语言",
    "settings.language.en": "English",
    "settings.language.zh": "中文",
    "settings.engine": "引擎",
    "settings.engine.auto": "auto（推荐 · 纯 Python，不启动 Chrome）",
    "settings.engine.http": "http（纯 Python）",
    "settings.engine.browser": "browser（Chrome 回退）",
    "settings.twitchHb": "Twitch 省内存心跳（不播视频，异常自动回退真播）",
    "settings.kickWs": "Kick 免播放心跳（WebSocket，不播视频，异常自动回退真播）",
    "settings.save": "保存设置",
    "settings.advancedHeading": "高级：看护参数（一般无需改动）",
    "settings.healthTick": "检查间隔（秒）",
    "settings.progressVerify": "进度核对间隔（秒）",
    "settings.stallMinutes": "停滞判定（分钟）",
    "settings.warmup": "启动宽限（秒）",
    "settings.restartAttempts": "重启次数",
    "settings.challengeBackoff": "人机验证冷却（秒）",
    "settings.unhealthyTicks": "异常容忍次数",
    "settings.hbGrace": "心跳起步宽限（分钟）",
    "settings.hbFallback": "心跳无进度回退真播（分钟）",
    "settings.twitchEnabled": "Twitch 启用",
    "settings.kickEnabled": "Kick 启用",
    "settings.saveAdvanced": "保存高级设置",
    "settings.backupHeading": "一键备份与还原",
    "settings.backupHelp": "备份包含配置、数据库和登录凭据，仅保存于本机 <code>%APPDATA%\\dropdeck\\backups</code>，请勿发给他人。还原后请重启 DropDeck。",
    "settings.backupNow": "立即备份",
    "settings.notifyTest": "测试桌面通知",
    "settings.statusHeading": "运行状态",
    "mode.manual": "仅关注列表（手动）",
    "mode.connected": "自动跑已连接游戏",
    "mode.all": "跑全部游戏，已连接优先",
    "duration.minutes": "{m} 分钟",
    "duration.hours": "{h} 小时 {m} 分钟",
    "account.notSignedIn": "未登录",
    "account.notSignedInPlatform": "{platform} 未登录",
    "board.thisChannel": "本频道 {elapsed} · {channel}",
    "board.idle": "空闲",
    "board.disabled": "已停用",
    "board.disable": "停用",
    "board.enable": "启用",
    "chip.connected": "已连接",
    "chip.linkNeeded": "需绑定",
    "chip.endsSoon": "快结束 · 剩 {h} 小时",
    "chip.claimed": "已领取",
    "chip.ready": "可领取",
    "chip.connect": "需绑定",
    "watched.empty": "{platform} 还没有关注活动 — 在下方搜索或点「显示全部」添加。",
    "watched.more": "…还有 {n} 个活动",
    "watched.allClaimed": "{name} · 已领完",
    "watched.pinAria": "置顶优先 {name}",
    "watched.pinTitle": "让这个游戏先跑",
    "watched.pin": "置顶",
    "watched.unwatchAria": "取消关注 {name}",
    "watched.excludeAria": "排除 {name}",
    "browser.noMatch": "没有匹配「{query}」的 {platform} 活动。",
    "browser.watch": "关注",
    "browser.unwatch": "取消关注",
    "browser.exclude": "排除",
    "browser.rewardsOne": "{n} 个奖励",
    "browser.rewardsMany": "{n} 个奖励",
    "browser.countShown": "显示 {shown} / {total} 个（已连接优先） — 输入关键字缩小范围",
    "browser.countTotal": "共 {n} 个活动（已连接优先）",
    "browser.colCampaign": "活动 / 游戏",
    "browser.colRewards": "奖励",
    "now.thisChannel": "本频道 · 累计 {total}",
    "now.waiting": "等待需要观看时长的活动",
    "now.state.Watching": "正在观看",
    "now.state.Idle": "空闲",
    "now.state.Stopped": "已停止",
    "now.state.Paused": "已暂停",
    "now.state.Error": "错误",
    "rewards.empty": "{platform} 暂无正在刷的活动。<br>在上面选一个活动并点 <b>关注</b>，或到「设置与备份」开启自动模式。",
    "rewards.more": "按已连接优先显示前 {shown} / {total} 个奖励",
    "rewards.colCampaign": "活动 / 奖励",
    "rewards.colProgress": "进度",
    "rewards.colStatus": "状态",
    "inventory.empty": "{platform} 还没有已领取或正在刷的奖励。<br>先在「挂机看板」关注活动，或开启自动模式。",
    "inventory.colReward": "奖励",
    "inventory.colLeft": "剩余",
    "inventory.linkAccount": "绑定账号",
    "inventory.claim": "领取",
    "inventory.more": "按可领取、已领取、已连接优先显示前 {shown} / {total} 个奖励",
    "inventory.summary": "共 {total} 个 · 已领取 {claimed} · 可领取 {ready}",
    "summary.watched": "今日观看",
    "summary.claimed": "今日领取",
    "summary.errors": "今日异常",
    "summary.chromeMemory": "Chrome 内存",
    "summary.notRunning": "未启动",
    "summary.claimedCount": "{n} 个",
    "summary.errorsCount": "{n} 次",
    "summary.pausedChip": "已暂停：{reason}",
    "summary.pausedPill": "已暂停 · {reason}",
    "pause.quiet_hours": "免打扰时段",
    "pause.daily_limit": "已达今日时长上限",
    "pause.all_done": "关注活动已全部领完",
    "check.auth.ok": "已登录",
    "check.auth.no": "未登录 — 请到「账号登录」完成登录",
    "check.enabled.ok": "已启用",
    "check.enabled.no": "已被停用 — 请到「设置与备份」启用",
    "check.watchlist.no": "当前模式下没有需要观看时长的活动 — 请先登录账号、在「挂机看板」关注活动，或到「设置与备份」开启自动模式",
    "check.ready_claims": "{detail} — 请到「掉落仓库」领取",
    "check.paused": "当前暂停：{reason}",
    "diagnose.ok": "正常",
    "diagnose.attention": "注意",
    "diagnose.overall": "整体",
    "diagnose.problemsOne": "发现 1 项需要注意",
    "diagnose.problems": "发现 {n} 项需要注意",
    "diagnose.allGood": "一切正常，正在按关注列表观看",
    "diagnose.noErrors": "最近没有异常记录。",
    "diagnose.tabs": "标签数",
    "diagnose.processes": "Chrome 进程",
    "diagnose.memory": "内存占用",
    "diagnose.engine": "引擎",
    "log.empty": "还没有记录。<br>选频道、暂停和领取的原因会显示在这里。",
    "accounts.waiting": "等待浏览器登录…",
    "accounts.signInAgain": "重新登录",
    "accounts.signIn": "登录",
    "accounts.signOut": "退出登录",
    "accounts.working": "处理中",
    "accounts.opening": "打开中",
    "accounts.signingOut": "退出中",
    "landing.connecting": "处理中",
    "backup.restore": "还原此备份",
    "backup.restoring": "还原中",
    "backup.empty": "还没有备份。点「立即备份」保存当前配置、数据库和登录凭据。",
    "priority.upAria": "上移 {name}",
    "priority.downAria": "下移 {name}",
    "priority.removeAria": "移除 {name}",
    "priority.empty": "还没有手动指定顺序，当前按「已连接 → 快结束优先」自动排。",
    "watchlist.hintManual": "手动模式：这里就是全部会挂机的活动，点 × 取消关注后不再跑它。",
    "watchlist.hintAuto": "自动模式下这里只是「额外固定关注」的活动，不写进来也会自动检查；点 × 只移除固定关注，仍会按运行模式自动跑。想彻底不跑，请在「挂机看板」对活动点「排除」。",
    "watchlist.removeAria": "移除固定关注 {name}",
    "watchlist.removeTitle": "只移出关注列表，不排除",
    "watchlist.claimedSuffix": " · 已领完",
    "watchlist.emptyManual": "关注列表为空，因此不会挂机。<br>请到「挂机看板」添加活动，或开启自动模式。",
    "watchlist.emptyAuto": "自动模式下无需手动固定关注；这里可额外固定优先活动。",
    "excluded.restoreAria": "恢复 {name}",
    "excluded.empty": "没有排除任何活动。",
    "settings.accountStatus": "未登录",
    "settings.disabled": "已停用",
    "settings.platformWatch": "{platform} 看护",
    "settings.engine.autoPlain": "auto（纯 Python HttpEngine，不启动 Chrome）",
    "settings.engine.autoHbBoth": "auto（纯 Python · Twitch/Kick 心跳，异常自动回退）",
    "settings.engine.autoHbTwitch": "auto（纯 Python · Twitch 心跳）",
    "settings.engine.autoHbKick": "auto（纯 Python · Kick 心跳）",
    "settings.rowMode": "运行模式",
    "settings.rowPriority": "优先游戏",
    "settings.rowPriorityDefault": "按快结束优先",
    "settings.rowEngine": "引擎",
    "settings.rowClaims": "领取策略",
    "pill.idlePlatform": "{platform} · 空闲",
    "pill.disconnected": "{platform} · 已断开",
    "pill.livePlatform": "{platform} · {channel}",
    "engine.autoBoth": "纯 Python · 双平台心跳",
    "engine.autoTwitch": "纯 Python · Twitch 心跳",
    "engine.autoKick": "纯 Python · Kick 心跳",
    "engine.autoHttp": "纯 Python · HttpEngine",
    "engine.mode": "引擎 {mode}",
    "modeDesc.manual": "当前：仅关注列表（手动） · {n} 个固定活动{priority}",
    "modeDesc.manualPriority": " · 优先：{list}",
    "modeDesc.auto": "当前：{mode} · 已检测到 {connected} 个已绑定游戏账号的活动{priority}",
    "modeDesc.autoPriority": " · 优先：{list}",
    "modeDesc.autoDefault": " · 快结束的会先跑",
    "ready.count": "当前有 {n} 个奖励可领取",
    "ready.none": "当前没有可领取的奖励",
    "ui.browseCollapse": "收起",
    "ui.showAll": "显示全部",
    "notice.failed": "操作失败",
    "notice.done": "完成",
    "priority.enterName": "请先输入游戏或活动名",
    "confirm.restore": "确定还原备份 {name} 吗？当前配置、数据库和登录凭据将被覆盖，之后需要重启 DropDeck。",
    "confirm.quit": "确定完全退出 DropDeck 吗？这会关闭 Chrome 标签页、结束挂机并停止管理页面。",
  },
};

let LANG = "en";

function t(key, vars) {
  const dict = I18N[LANG] || I18N.en;
  let text = dict[key];
  if (text === undefined) text = I18N.en[key];
  if (text === undefined) text = key;
  if (vars) {
    for (const [name, value] of Object.entries(vars)) {
      text = text.split(`{${name}}`).join(String(value));
    }
  }
  return text;
}

function applyLanguage(lang) {
  const next = lang === "zh" ? "zh" : "en";
  if (next === LANG && applyLanguage._applied) return;
  LANG = next;
  applyLanguage._applied = true;
  document.documentElement.lang = next === "zh" ? "zh-CN" : "en";
  document.title = t("page.title");
  for (const el of document.querySelectorAll("[data-i18n]")) el.innerHTML = t(el.dataset.i18n);
  for (const el of document.querySelectorAll("[data-i18n-placeholder]")) {
    el.placeholder = t(el.dataset.i18nPlaceholder);
  }
  for (const el of document.querySelectorAll("[data-i18n-aria-label]")) {
    el.setAttribute("aria-label", t(el.dataset.i18nAriaLabel));
  }
  const select = $("set-guard-language");
  if (select) select.value = next;
  applyTheme(document.documentElement.dataset.theme || "macos");
}

const MODE_TEXT = () => ({
  manual: t("mode.manual"),
  connected: t("mode.connected"),
  all: t("mode.all"),
});
const fmt = (v) => String(v ?? "").replace(/[&<>"]/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const normGame = (v) => String(v || "").replace(/[-_]/g, " ").toLowerCase().replace(/\s+/g, " ").trim();
const priorityEntry = (v) => {
  const raw = String(v || "").trim();
  const m = /^(twitch|kick):(.+)$/i.exec(raw);
  return m ? {platform: m[1].toLowerCase(), name: m[2].trim()} : {platform: "", name: raw};
};

function setHtml(target, html) {
  const el = typeof target === "string" ? $(target) : target;
  if (!el || el._html === html) return;
  el.innerHTML = html;
  el._html = html;
}

function applyTheme(theme) {
  const value = theme === "classic" ? "classic" : "macos";
  document.documentElement.dataset.theme = value;
  try { localStorage.setItem("dropdeck-theme", value); } catch (_) {}
  const toggle = document.querySelector('[data-act="toggle-theme"]');
  if (toggle) toggle.textContent = t(value === "macos" ? "theme.toClassic" : "theme.toMacos");
  const select = $("set-ui-theme");
  if (select) select.value = value;
}

function minutesText(sec) {
  const m = Math.floor((sec || 0) / 60);
  return m >= 60 ? t("duration.hours", {h: Math.floor(m / 60), m: m % 60})
                 : t("duration.minutes", {m});
}

/* ------------------------------------------------------------- navigation */
function show(section) {
  const known = ["mine", "inventory", "accounts", "diagnose", "log", "settings"];
  if (!known.includes(section)) section = "mine";
  for (const el of document.querySelectorAll("section[id^=section-]")) {
    el.hidden = el.id !== "section-" + section;
  }
  for (const button of document.querySelectorAll("nav button")) {
    if (button.dataset.go === section) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
}
for (const button of document.querySelectorAll("nav button")) {
  button.addEventListener("click", () => {
    location.hash = button.dataset.go;
    show(button.dataset.go);
  });
}

/* ------------------------------------------------------------------ views */
function meter(pct, done) {
  const width = Math.max(0, Math.min(100, pct));
  return `<div class="meter"><div class="meter-track"><div class="meter-fill${done ? " done" : ""}"
    style="width:${width}%"></div></div><span class="num faint">${pct}%</span></div>`;
}

function renderWho(accounts) {
  setHtml("who", accounts.map((a) => a.signed_in
    ? `<b>${fmt(a.label)}</b> ${fmt(a.username)}`
    : `<span class="faint">${fmt(t("account.notSignedInPlatform", {platform: a.label}))}</span>`).join("<br>"));
}

function platformAccount(accounts, platform) {
  return accounts.find((a) => a.platform === platform) || {platform, label: LABELS[platform],
                                                             username: t("account.notSignedIn"), signed_in: false};
}

const ui = {search: {twitch: "", kick: ""}, browse: {twitch: false, kick: false},
            campaigns: [], mode: "manual", priority: []};

function stateLabel(state) {
  const key = "now.state." + state;
  const text = t(key);
  return text === key ? String(state) : text;
}

function renderBoard(platform, accounts, miner) {
  const account = platformAccount(accounts, platform);
  const who = account.signed_in ? account.username : t("account.notSignedIn");
  const watching = miner.state === "Watching";
  const enabled = account.enabled !== false;
  const status = watching ? t("board.thisChannel", {elapsed: miner.elapsed_text, channel: miner.channel})
    : enabled ? t("board.idle") : t("board.disabled");
  setHtml("board-" + platform,
    `<span class="board-platform">${LABELS[platform]}</span>` +
    `<span class="board-user">${fmt(who)}</span>` +
    `<span class="board-time${watching ? " live" : ""}">${fmt(status)}</span>` +
    `<button type="button" class="btn${enabled ? "" : " primary"}" data-act="set-platform"` +
    ` data-platform="${platform}" data-enabled="${enabled}">${enabled ? t("board.disable") : t("board.enable")}</button>`);
}

function allClaimed(c) {
  return c.rewards.length > 0 && c.rewards.every((r) => r.claimed);
}

function priorityRank(c) {
  const names = new Set([c.name, c.game || "", c.slug || ""].filter(Boolean).map(normGame));
  for (let i = 0; i < ui.priority.length; i++) {
    const entry = priorityEntry(ui.priority[i]);
    if ((!entry.platform || entry.platform === c.platform) && names.has(normGame(entry.name))) {
      return i;
    }
  }
  return ui.priority.length;
}

function sortPriority(campaigns) {
  return [...campaigns].sort((a, b) =>
    (a.connected === true ? 0 : 1) - (b.connected === true ? 0 : 1) ||
    priorityRank(a) - priorityRank(b) ||
    (a.watched && !b.watched ? -1 : b.watched && !a.watched ? 1 : 0) ||
    (a.ends_in_hours ?? 9e9) - (b.ends_in_hours ?? 9e9));
}

function connectedBadge(c) {
  let out = "";
  if (c.connected === true) out += `<span class="chip ok">${t("chip.connected")}</span> `;
  else if (c.connected === false && c.connect_url) out += `<span class="chip ready">${t("chip.linkNeeded")}</span> `;
  if (c.ends_in_hours !== null && c.ends_in_hours !== undefined && c.ends_in_hours <= 24) {
    out += `<span class="chip ready">${fmt(t("chip.endsSoon", {h: Math.max(1, Math.ceil(c.ends_in_hours))}))}</span> `;
  }
  return out;
}

const priorityTarget = (c) => c.game || c.name;

function renderWatchedChips(platform, campaigns) {
  const watched = sortPriority(campaigns.filter((c) => c.platform === platform && c.watched));
  const holder = $("watched-" + platform);
  if (!watched.length) {
    setHtml(holder, `<span class="faint">${fmt(t("watched.empty", {platform: LABELS[platform]}))}</span>`);
    return;
  }
  const shown = watched.slice(0, MAX_LISTED);
  const more = watched.length > shown.length
    ? `<span class="chip">${fmt(t("watched.more", {n: watched.length - shown.length}))}</span>` : "";
  setHtml(holder, shown.map((c) => allClaimed(c)
    ? `<span class="chip ok">${fmt(t("watched.allClaimed", {name: c.name}))}
    <button type="button" aria-label="${fmt(t(ui.mode === "manual" ? "watched.unwatchAria" : "watched.excludeAria", {name: c.name}))}"
            data-act="unwatch" data-platform="${platform}" data-name="${fmt(c.name)}"
            data-act-label="${t("accounts.working")}">×</button></span>`
    : `<span class="chip watch">${connectedBadge(c)}${fmt(c.name)}${
    c.game ? ` <span class="faint">· ${fmt(c.game)}</span>` : ""}
    <button type="button" aria-label="${fmt(t("watched.pinAria", {name: priorityTarget(c)}))}" data-act="priority"
            data-op="add" data-name="${fmt(priorityTarget(c))}"
            title="${fmt(t("watched.pinTitle"))}" data-act-label="${t("accounts.working")}">${t("watched.pin")}</button>
    <button type="button" aria-label="${fmt(t(ui.mode === "manual" ? "watched.unwatchAria" : "watched.excludeAria", {name: c.name}))}" data-act="unwatch"
            data-platform="${platform}" data-name="${fmt(c.name)}"
            data-act-label="${t("accounts.working")}">×</button></span>`).join("") + more);
}

function renderCampaignBrowser(platform, campaigns) {
  const holder = $("campaigns-" + platform);
  const query = ui.search[platform];
  const open = ui.browse[platform] || query.length > 0;
  holder.hidden = !open;
  if (!open) { setHtml(holder, ""); return; }
  let mine = campaigns.filter((c) => c.platform === platform);
  if (query) {
    mine = mine.filter((c) => `${c.name} ${c.game || ""}`.toLowerCase().includes(query));
  }
  mine = sortPriority(mine);
  if (!mine.length) {
    setHtml(holder, `<div class="empty">${fmt(t("browser.noMatch", {query, platform: LABELS[platform]}))}</div>`);
    return;
  }
  const shown = mine.slice(0, 80);
  const rows = shown.map((c) => {
    const button = allClaimed(c)
      ? `<span class="chip ok" data-state="claimed">${t("chip.claimed")}</span>`
      : c.watched
        ? `<button type="button" class="btn danger" data-act="unwatch"
              data-platform="${platform}" data-name="${fmt(c.name)}"
              data-act-label="${t("accounts.working")}">${ui.mode === "manual" ? t("browser.unwatch") : t("browser.exclude")}</button>`
        : `<button type="button" class="btn primary" data-act="watch"
              data-platform="${platform}" data-name="${fmt(c.name)}"
              data-act-label="${t("accounts.working")}">${t("browser.watch")}</button>`;
    const pin = `<button type="button" class="btn" data-act="priority" data-op="add"
            data-name="${fmt(priorityTarget(c))}" title="${fmt(t("watched.pinTitle"))}"
            data-act-label="${t("accounts.working")}">${t("watched.pin")}</button>`;
    const rewardCount = c.rewards.length === 1
      ? t("browser.rewardsOne", {n: c.rewards.length})
      : t("browser.rewardsMany", {n: c.rewards.length});
    return `<tr>
      <td><div>${connectedBadge(c)}${fmt(c.name)}</div><div class="faint truncate">${fmt(c.game || "—")}</div></td>
      <td class="num faint">${rewardCount}</td>
      <td class="actions">${pin} ${button}</td>
    </tr>`;
  }).join("");
  const count = mine.length > shown.length
    ? t("browser.countShown", {shown: shown.length, total: mine.length})
    : t("browser.countTotal", {n: mine.length});
  setHtml(holder, `<p class="browse-count">${count}</p><table>
    <thead><tr><th>${t("browser.colCampaign")}</th><th>${t("browser.colRewards")}</th><th></th></tr></thead>
    <tbody>${rows}</tbody></table>`);
}

function fmtCountdown(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function renderNow(platform, miner) {
  if (miner.state === "Watching") {
    setHtml("now-" + platform, `<div class="now-line">
      <span class="now-channel">${fmt(miner.channel)}</span>
      <span class="now-campaign">${fmt(miner.campaign)}</span>
      <span class="clock">${fmt(miner.elapsed_text)}</span>
      <span class="muted">${fmt(t("now.thisChannel", {total: miner.total_text}))}</span>
    </div>`);
  } else {
    const detail = miner.detail || t("now.waiting");
    setHtml("now-" + platform, `<div class="now-line">
      <span class="now-channel" style="font-size:15px">${fmt(stateLabel(miner.state))}</span>
      <span class="muted">${fmt(detail)}</span>
    </div>`);
  }
}

function renderWatchedRewards(platform, campaigns) {
  const watched = sortPriority(campaigns.filter((c) => c.platform === platform && c.watched));
  if (!watched.length) {
    setHtml("rewards-" + platform, `<div class="empty">${t("rewards.empty", {platform: LABELS[platform]})}</div>`);
    return;
  }
  const rows = [];
  let total = 0;
  for (const c of watched) {
    for (const r of c.rewards) {
      total += 1;
      if (rows.length >= MAX_LISTED) continue;
      const chip = r.claimed ? `<span class="chip ok">${t("chip.claimed")}</span>`
        : r.ready ? (needsConnect(c) ? `<span class="chip watch">${t("chip.connect")}</span>`
          : `<span class="chip ready">${t("chip.ready")}</span>`) : "";
      rows.push(`<tr>
        <td><div>${connectedBadge(c)}${fmt(c.name)}</div><div class="faint truncate">${fmt(r.name)}</div></td>
        <td>${meter(r.pct, r.claimed)}</td>
        <td>${chip}</td>
        <td class="num">${fmtCountdown(r.left_seconds ?? 0)}</td>
      </tr>`);
    }
  }
  const more = total > rows.length
    ? `<p class="faint">${fmt(t("rewards.more", {shown: rows.length, total}))}</p>` : "";
  setHtml("rewards-" + platform, `<table>
    <thead><tr><th>${t("rewards.colCampaign")}</th><th>${t("rewards.colProgress")}</th><th>${t("rewards.colStatus")}</th><th>${t("inventory.colLeft")}</th></tr></thead>
    <tbody>${rows.join("")}</tbody></table>${more}`);
}

function needsConnect(c) {
  return !!(c.connect_url && c.app_connected === false && c.connect_url.startsWith("https://"));
}

function renderInventory(platform, campaigns) {
  const holder = $("inventory-" + platform);
  const all = campaigns.filter((c) => c.platform === platform)
    .flatMap((c) => c.rewards.map((r) => ({...r, campaign: c.name, watched: c.watched,
      connected: c.connected, connect_url: c.connect_url, app_connected: c.app_connected})))
    .filter((r) => r.claimed || r.ready || r.watched);
  const ready = all.filter((r) => r.ready && !r.claimed);
  if (!all.length) {
    setHtml(holder, `<div class="empty">${t("inventory.empty", {platform: LABELS[platform]})}</div>`);
    return 0;
  }
  const claimed = all.filter((r) => r.claimed).length;
  const shown = [...all].sort((a, b) =>
    (a.ready && !a.claimed ? 0 : 1) - (b.ready && !b.claimed ? 0 : 1) ||
    (a.claimed ? 0 : 1) - (b.claimed ? 0 : 1) ||
    (a.connected === true ? 0 : 1) - (b.connected === true ? 0 : 1) ||
    b.pct - a.pct).slice(0, MAX_LISTED);
  const rows = shown.map((r) => {
    const status = r.claimed ? `<span class="chip ok">${t("chip.claimed")}</span>`
      : r.ready ? `<span class="chip ready">${t("chip.ready")}</span>` : "";
    let action = "";
    if (r.ready && !r.claimed) {
      action = needsConnect(r)
        ? `<a class="btn primary" href="${fmt(r.connect_url)}" target="_blank"
             rel="noopener">${t("inventory.linkAccount")}</a>`
        : `<button type="button" class="btn primary" data-act="claim"
             data-campaign="${fmt(r.campaign)}" data-reward="${fmt(r.id)}"
             data-act-label="${t("accounts.working")}">${t("inventory.claim")}</button>`;
    }
    return `<tr>
      <td><div>${connectedBadge(r)}${fmt(r.name)}</div><div class="faint truncate">${fmt(r.campaign)}</div></td>
      <td>${meter(r.pct, r.claimed)}</td>
      <td>${status}</td>
      <td class="num">${fmtCountdown(r.left_seconds ?? 0)}</td>
      <td class="actions">${action}</td>
    </tr>`;
  });
  const more = all.length > shown.length
    ? `<p class="faint">${fmt(t("inventory.more", {shown: shown.length, total: all.length}))}</p>` : "";
  setHtml(holder,
    `<p class="muted" style="margin:0 0 12px">${fmt(t("inventory.summary", {total: all.length, claimed, ready: ready.length}))}</p>
     <table><thead><tr><th>${t("inventory.colReward")}</th><th>${t("rewards.colProgress")}</th><th>${t("rewards.colStatus")}</th><th>${t("inventory.colLeft")}</th><th></th></tr></thead>
     <tbody>${rows.join("")}</tbody></table>${more}`);
  return ready.length;
}

function renderSummary(guardState) {
  const s = (guardState && guardState.summary) || {watched_seconds: 0, claimed: 0, errors: 0, sessions: 0};
  const paused = guardState && guardState.reason;
  const browser = (guardState && guardState.browser) || {};
  const reason = paused ? t("pause." + paused, {}) : "";
  const pauseText = reason === "pause." + paused ? paused : reason;
  setHtml("daily-summary",
    `<div class="summary-grid">
       <div><span class="faint">${t("summary.watched")}</span><b>${minutesText(s.watched_seconds)}</b></div>
       <div><span class="faint">${t("summary.claimed")}</span><b>${fmt(t("summary.claimedCount", {n: s.claimed}))}</b></div>
       <div><span class="faint">${t("summary.errors")}</span><b>${fmt(t("summary.errorsCount", {n: s.errors}))}</b></div>
       <div><span class="faint">${t("summary.chromeMemory")}</span><b>${browser.mib ? browser.mib + " MiB" : t("summary.notRunning")}</b></div>
     </div>` +
    (paused ? `<p class="chip ready" style="margin-top:10px">${fmt(t("summary.pausedChip", {reason: pauseText}))}</p>` : ""));
  const pill = $("guard-pill");
  pill.hidden = !paused;
  if (paused) pill.textContent = t("summary.pausedPill", {reason: pauseText});
}

function pauseLabel(reason) {
  const key = "pause." + reason;
  const text = t(key);
  return text === key ? reason : text;
}

function checkText(c) {
  switch (c.code) {
    case "auth": return c.ok ? t("check.auth.ok") : t("check.auth.no");
    case "enabled": return c.ok ? t("check.enabled.ok") : t("check.enabled.no");
    case "watchlist": return c.ok ? c.detail : t("check.watchlist.no");
    case "ready_claims": return t("check.ready_claims", {detail: c.detail});
    case "paused": return t("check.paused", {reason: pauseLabel(c.detail)});
    default: return c.detail;
  }
}

function renderDiagnostics(state) {
  const diag = state.diagnostics || {checks: [], recent_errors: []};
  const rows = (diag.checks || []).map((c) => {
    const text = checkText(c);
    const label = c.platform ? LABELS[c.platform] : t("diagnose.overall");
    return `<div class="diag-row">
      <span class="chip ${c.ok ? "ok" : "ready"}">${c.ok ? t("diagnose.ok") : t("diagnose.attention")}</span>
      <span class="muted">${fmt(label)}</span>
      <span>${fmt(text)}</span>
    </div>`;
  });
  const problems = (diag.checks || []).filter((c) => !c.ok).length;
  setHtml("diagnostics-list",
    (problems ? `<p class="chip ready" style="margin-top:0">${fmt(problems === 1 ? t("diagnose.problemsOne") : t("diagnose.problems", {n: problems}))}</p>`
              : `<p class="chip ok" style="margin-top:0">${t("diagnose.allGood")}</p>`) +
    `<div class="diag-list">${rows.join("")}</div>`);

  const errors = diag.recent_errors || [];
  setHtml("diagnostics-errors", errors.length
    ? `<div class="diag-list">${errors.map((e) => `<div class="diag-row">
         <span class="num faint">${fmt(e.ts)}</span><span class="chip ready">${fmt(e.platform)}</span>
         <span><b>${fmt(e.kind)}</b> · ${fmt(e.detail)}</span></div>`).join("")}</div>`
    : `<div class="empty">${t("diagnose.noErrors")}</div>`);

  const browser = (state.guard && state.guard.browser) || {};
  setHtml("diagnostics-browser", `<div class="summary-grid">
      <div><span class="faint">${t("diagnose.tabs")}</span><b>${browser.tabs ?? 0} / 2</b></div>
      <div><span class="faint">${t("diagnose.processes")}</span><b>${browser.processes ?? 0}</b></div>
      <div><span class="faint">${t("diagnose.memory")}</span><b>${browser.mib ?? 0} MiB</b></div>
      <div><span class="faint">${t("diagnose.engine")}</span><b>${fmt(state.engine)}</b></div>
    </div>`);
}

function renderLog(decisions) {
  if (!decisions.length) {
    setHtml("log", `<div class="empty">${t("log.empty")}</div>`);
    return;
  }
  setHtml("log", `<ul class="rows">${decisions.map((d) => `<li>
      <span class="num faint">${fmt(d.ts)}</span>
      <span class="kind">${fmt(d.kind)}</span>
      <span class="detail">${fmt(d.detail)}</span></li>`).join("")}</ul>`);
}

function renderAccountsList(accounts, auth) {
  const box = $("auth-status");
  const state = auth && auth.state;
  if (state === "waiting" || state === "saved" || state === "error") {
    box.hidden = false;
    box.className = "auth-status " + state;
    box.textContent = auth.message || state;
  } else {
    box.hidden = true;
  }
  setHtml("accounts-list", accounts.map((a) => {
    const signed = a.signed_in;
    const busy = state === "waiting" && auth.platform === a.platform;
    const controls = busy
      ? `<span class="chip ready">${t("accounts.waiting")}</span>`
      : `<button type="button" class="btn primary" data-act="sign_in" data-platform="${fmt(a.platform)}"
           data-act-label="${t("accounts.opening")}">${signed ? t("accounts.signInAgain") : t("accounts.signIn")}</button>` +
        (signed ? ` <button type="button" class="btn danger" data-act="sign_out"
           data-platform="${fmt(a.platform)}" data-act-label="${t("accounts.signingOut")}">${t("accounts.signOut")}</button>` : "");
    return `<div class="account-row">
      <div><div class="account-name">${fmt(a.label)}</div>
           <div class="${signed ? "muted" : "faint"}">${signed ? fmt(a.username) : t("account.notSignedIn")}</div></div>
      <div class="account-actions">${controls}</div>
    </div>`;
  }).join(""));
}

let settingsLoaded = false;
function renderSettingsForm(settings) {
  if (settingsLoaded || !settings) return;
  const all = {...settings.miner, ...settings.guard};
  for (const [key, value] of Object.entries(all)) {
    const input = document.querySelector(`[data-setting="guard.${key}"], [data-setting="miner.${key}"]`);
    if (input) {
      if (input.type === "checkbox") input.checked = !!value;
      else input.value = value ?? "";
    }
  }
  $("set-engine").value = settings.engine;
  $("set-watch-mode").value = settings.watch_mode || "manual";
  $("set-twitch-enabled").checked = !!settings.accounts.twitch;
  $("set-kick-enabled").checked = !!settings.accounts.kick;
  $("set-policies-default-claims").value = settings.claims_policy || "ask";
  $("set-guard-language").value = settings.guard?.language === "zh" ? "zh" : "en";
  applyTheme(settings.ui?.theme || document.documentElement.dataset.theme || "macos");
  settingsLoaded = true;
}

function collectSettings() {
  const values = {};
  for (const input of document.querySelectorAll("[data-setting]")) {
    const key = input.dataset.setting;
    if (input.type === "checkbox") values[key] = input.checked;
    else if (input.type === "number") values[key] = Number(input.value);
    else values[key] = input.value;
  }
  return values;
}

function renderBackups(backups) {
  const list = backups || [];
  setHtml("backup-list", list.length
    ? `<div class="diag-list">${list.map((b) => `<div class="diag-row">
         <span class="muted">${fmt(b.name)}</span><span class="num faint">${b.size_kb} KB</span>
         <button type="button" class="btn danger" data-act="restore" data-name="${fmt(b.name)}"
                 data-act-label="${t("backup.restoring")}">${t("backup.restore")}</button></div>`).join("")}</div>`
    : `<div class="faint">${t("backup.empty")}</div>`);
}

function renderPriorityList(state) {
  const list = state.game_priority || [];
  setHtml("game-priority", list.length
    ? list.map((w, i) => {
        const entry = priorityEntry(w);
        const label = entry.platform ? `${LABELS[entry.platform] || entry.platform} · ${entry.name}`
                                     : entry.name;
        return `<span class="chip watch">#${i + 1} ${fmt(label)}
          <button type="button" aria-label="${fmt(t("priority.upAria", {name: entry.name}))}" data-act="priority"
                  data-op="up" data-name="${fmt(w)}" data-act-label="${t("accounts.working")}">↑</button>
          <button type="button" aria-label="${fmt(t("priority.downAria", {name: entry.name}))}" data-act="priority"
                  data-op="down" data-name="${fmt(w)}" data-act-label="${t("accounts.working")}">↓</button>
          <button type="button" aria-label="${fmt(t("priority.removeAria", {name: entry.name}))}" data-act="priority"
                  data-op="remove" data-name="${fmt(w)}" data-act-label="${t("accounts.working")}">×</button></span>`;
      }).join("")
    : `<div class="faint">${t("priority.empty")}</div>`);
  const games = [...new Set((state.campaigns || []).map((c) => c.game || c.name).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b, LANG === "zh" ? "zh" : "en"));
  setHtml("priority-games", games.map((g) => `<option value="${fmt(g)}"></option>`).join(""));
}

function renderSettings(state) {
  setHtml("watchlist-hint", state.watch_mode === "manual"
    ? t("watchlist.hintManual") : t("watchlist.hintAuto"));
  const perPlatform = state.watchlists || {};
  const nameClaimed = (platform, name) => {
    const key = (name || "").trim().toLowerCase();
    return (state.campaigns || []).some((c) => c.platform === platform && allClaimed(c) &&
      (c.name.trim().toLowerCase() === key || (c.slug || "").trim().toLowerCase() === key.replace(/[ _]+/g, "-")));
  };
  const chips = [];
  for (const platform of PLATFORMS) {
    for (const w of (perPlatform[platform] || [])) {
      const claimed = nameClaimed(platform, w);
      chips.push(`<span class="chip ${claimed ? "ok" : "watch"}"><span class="faint">${LABELS[platform]}</span> ${fmt(w)}${claimed ? t("watchlist.claimedSuffix") : ""}
        <button type="button" aria-label="${fmt(t("watchlist.removeAria", {name: w}))}"
                title="${fmt(t("watchlist.removeTitle"))}"
                data-act="unpin" data-platform="${platform}" data-name="${fmt(w)}"
                data-act-label="${t("accounts.working")}">×</button></span>`);
    }
  }
  setHtml("watchlist", chips.length ? chips.join("")
    : `<div class="empty" style="padding:8px 0">${state.watch_mode === "manual"
        ? t("watchlist.emptyManual") : t("watchlist.emptyAuto")}</div>`);
  const excluded = state.excluded || [];
  setHtml("excluded", excluded.length
    ? excluded.map((w) => {
        const colon = w.indexOf(":");
        const platform = colon > 0 ? w.slice(0, colon) : "";
        return `<span class="chip">${platform ? `${LABELS[platform] || platform} · ` : ""}${fmt(colon > 0 ? w.slice(colon + 1) : w)}
        <button type="button" aria-label="${fmt(t("excluded.restoreAria", {name: w}))}" data-act="watch"
                data-platform="${fmt(platform)}" data-name="${fmt(colon > 0 ? w.slice(colon + 1) : w)}"
                data-act-label="${t("accounts.working")}">×</button></span>`;
      }).join("")
    : `<div class="faint">${t("excluded.empty")}</div>`);
  const accounts = state.accounts.map((a) =>
    `<div class="settings-row"><dt>${fmt(a.label)}</dt>
     <dd>${a.signed_in ? fmt(a.username) : `<span class="faint">${t("settings.accountStatus")}</span>`}
     ${a.enabled ? "" : ` <span class="chip watch">${t("settings.disabled")}</span>`}</dd></div>`).join("");
  const miners = PLATFORMS.map((p) =>
    `<div class="settings-row"><dt>${fmt(t("settings.platformWatch", {platform: LABELS[p]}))}</dt>
     <dd>${fmt(stateLabel(state.miners[p].state))}${state.miners[p].channel ? " · " + fmt(state.miners[p].channel) : ""}</dd></div>`).join("");
  const claims = {
    auto: t("settings.claims.auto"),
    ask: t("settings.claims.ask"),
    never: t("settings.claims.never"),
  };
  const hb = state.settings && state.settings.miner && state.settings.miner.twitch_heartbeat;
  const kw = state.settings && state.settings.miner && state.settings.miner.kick_websocket;
  let engineText;
  if (state.engine !== "auto") engineText = fmt(state.engine);
  else if (hb && kw) engineText = t("settings.engine.autoHbBoth");
  else if (hb) engineText = t("settings.engine.autoHbTwitch");
  else if (kw) engineText = t("settings.engine.autoHbKick");
  else engineText = t("settings.engine.autoPlain");
  const priorityText = (ui.priority || []).length
    ? ui.priority.map((p) => fmt(priorityEntry(p).name)).join(" → ")
    : t("settings.rowPriorityDefault");
  setHtml("settings-rows", `
    <div class="settings-row"><dt>${t("settings.rowMode")}</dt><dd>${fmt(MODE_TEXT()[ui.mode] || ui.mode)}</dd></div>
    <div class="settings-row"><dt>${t("settings.rowPriority")}</dt><dd>${priorityText}</dd></div>
    <div class="settings-row"><dt>${t("settings.rowEngine")}</dt><dd>${engineText}</dd></div>
    <div class="settings-row"><dt>${t("settings.rowClaims")}</dt><dd>${fmt(claims[state.settings.claims_policy] || state.settings.claims_policy)}</dd></div>
    ${accounts}${miners}`);
}

function renderPills(state) {
  for (const platform of PLATFORMS) {
    const pill = $("pill-" + platform);
    const miner = state.miners[platform];
    const watching = miner.state === "Watching";
    pill.textContent = watching
      ? t("pill.livePlatform", {platform: LABELS[platform], channel: miner.channel})
      : t("pill.idlePlatform", {platform: LABELS[platform]});
    pill.className = "pill" + (watching ? " live" : "");
  }
  const hb = state.settings && state.settings.miner && state.settings.miner.twitch_heartbeat;
  const kw = state.settings && state.settings.miner && state.settings.miner.kick_websocket;
  $("engine").textContent = state.engine === "auto"
    ? (hb && kw ? t("engine.autoBoth") : hb ? t("engine.autoTwitch") : kw ? t("engine.autoKick") : t("engine.autoHttp"))
    : t("engine.mode", {mode: state.engine});
  const mode = state.watch_mode || state.settings?.watch_mode || "manual";
  ui.mode = mode;
  const connectedCount = (state.campaigns || []).filter((c) => c.connected === true).length;
  const priorityTop = (ui.priority || []).slice(0, 3).map((p) => priorityEntry(p).name).join(" → ");
  setHtml("mode-desc", mode === "manual"
    ? t("modeDesc.manual", {
        n: (state.watchlist || []).length,
        priority: priorityTop ? t("modeDesc.manualPriority", {list: priorityTop}) : "",
      })
    : t("modeDesc.auto", {
        mode: MODE_TEXT()[mode] || mode,
        connected: connectedCount,
        priority: priorityTop ? t("modeDesc.autoPriority", {list: priorityTop}) : t("modeDesc.autoDefault"),
      }));
}

function render(state) {
  const language = state.settings?.guard?.language === "zh" ? "zh" : "en";
  applyLanguage(language);
  ui.campaigns = state.campaigns;
  ui.priority = state.game_priority || [];
  renderWho(state.accounts);
  renderPills(state);
  renderSummary(state.guard);
  for (const platform of PLATFORMS) {
    const miner = state.miners[platform] || {state: "Idle", detail: "", channel: null};
    renderBoard(platform, state.accounts, miner);
    renderNow(platform, miner);
    renderWatchedChips(platform, state.campaigns);
    renderCampaignBrowser(platform, ui.campaigns);
    renderWatchedRewards(platform, state.campaigns);
  }
  const readyTotal = PLATFORMS.reduce(
    (sum, p) => sum + renderInventory(p, state.campaigns.filter((c) => c.platform === p)), 0
  );
  $("ready-count").textContent = readyTotal
    ? t("ready.count", {n: readyTotal}) : t("ready.none");
  $("claim-all").disabled = readyTotal === 0;
  renderLog(state.decisions);
  renderAccountsList(state.accounts, state.auth);
  renderDiagnostics(state);
  renderSettings(state);
  renderPriorityList(state);
  renderSettingsForm(state.settings);
  renderBackups(state.backups);
}

for (const platform of PLATFORMS) {
  $("search-" + platform).addEventListener("input", (event) => {
    ui.search[platform] = event.target.value.trim().toLowerCase();
    renderCampaignBrowser(platform, ui.campaigns);
  });
}
document.addEventListener("click", (event) => {
  const go = event.target.closest("[data-go]:not(nav button)");
  if (go) {
    location.hash = go.dataset.go;
    show(go.dataset.go);
    return;
  }
  const browse = event.target.closest("[data-browse]");
  if (!browse) return;
  const platform = browse.dataset.browse;
  ui.browse[platform] = !ui.browse[platform];
  browse.textContent = ui.browse[platform] ? t("ui.browseCollapse") : t("ui.showAll");
  renderCampaignBrowser(platform, ui.campaigns);
});

/* ---------------------------------------------------------------- actions */
let noticeTimer = null;
function notice(text, isError) {
  const box = $("notice");
  box.textContent = isError ? text : (text || "").trim().split("\n").slice(-2).join(" · ");
  box.className = "notice" + (isError ? " error" : "");
  clearTimeout(noticeTimer);
  if (!isError) noticeTimer = setTimeout(() => { box.textContent = ""; }, 7000);
}

async function act(payload, button) {
  if (button) button.disabled = true;
  try {
    const response = await fetch("/api/action", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
    });
    const body = await response.json();
    if (!body.ok) throw new Error(body.output || body.error || t("notice.failed"));
    notice(body.output || t("notice.done"), false);
    await poll();
  } catch (err) {
    notice(err.message || String(err), true);
  } finally {
    if (button) button.disabled = false;
  }
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-act]");
  if (!button) return;
  if (button.dataset.act === "save-settings") {
    const values = collectSettings();
    act({action: "settings", values}, button).then(() => {
      if (values["ui.theme"]) applyTheme(values["ui.theme"]);
      if (values["guard.language"]) applyLanguage(values["guard.language"]);
    });
    return;
  }
  if (button.dataset.act === "toggle-theme") {
    const next = document.documentElement.dataset.theme === "macos" ? "classic" : "macos";
    applyTheme(next);
    act({action: "settings", values: {"ui.theme": next}}, button);
    return;
  }
  if (button.dataset.act === "priority" && button.dataset.op === "add-from-input") {
    const input = $("priority-input");
    const name = (input.value || "").trim();
    if (!name) { notice(t("priority.enterName"), true); return; }
    act({action: "priority", op: "add", name}, button).then(() => { input.value = ""; });
    return;
  }
  if (button.dataset.act === "set-platform") {
    act({action: "set-platform", platform: button.dataset.platform}, button);
    return;
  }
  if (button.dataset.act === "restore") {
    if (!confirm(t("confirm.restore", {name: button.dataset.name}))) return;
    act({action: "restore", name: button.dataset.name}, button);
    return;
  }
  if (button.dataset.act === "quit") {
    if (!confirm(t("confirm.quit"))) return;
    act({action: "quit"}, button);
    return;
  }
  const payload = {action: button.dataset.act};
  if (button.dataset.name) payload.name = button.dataset.name;
  if (button.dataset.campaign) payload.campaign = button.dataset.campaign;
  if (button.dataset.reward) payload.reward_id = button.dataset.reward;
  if (button.dataset.platform) payload.platform = button.dataset.platform;
  act(payload, button);
});

/* ------------------------------------------------------------------ poll */
async function poll() {
  try {
    const response = await fetch("/api/state", {cache: "no-store"});
    const {state} = await response.json();
    render(state);
  } catch (err) {
    for (const platform of PLATFORMS) {
      const pill = $("pill-" + platform);
      pill.textContent = t("pill.disconnected", {platform: LABELS[platform]});
      pill.className = "pill";
    }
  }
}

applyLanguage("en");
show(location.hash.replace("#", "") || "mine");
window.addEventListener("hashchange", () => show(location.hash.replace("#", "") || "mine"));
poll();
setInterval(poll, 1000);
