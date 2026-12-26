# <img src="assets/lyrebot.png" alt="" height="40" align="absmiddle"> LyreBot

把文本曲谱变成定时的键盘按键，在原神等游戏里自动弹琴。曲谱可以手写，也可以从 MIDI 文件、录音或自己的演奏生成，还能导出成简谱。只支持 Windows。

## 下载

到 [Releases](https://github.com/JasonZiY/LyreBot/releases/latest) 下载名字以 `-portable.zip` 结尾的那个文件，例如 `LyreBot-3.34.2-portable.zip`。它自带 Python，不用另外安装什么。

1. 解压之前，先右键这个 zip，选「属性」，勾选「常规」页最下面的「解除锁定」，再点「确定」。不然启动时 Windows 会弹出安全警告。
2. 解压到一个自己找得到的普通文件夹，例如 `D:\`，里面会多出一个 `LyreBot` 文件夹。曲谱、MIDI 和录音都放在这个文件夹里。
3. 文件夹里的 `使用说明.pdf` 和这一页内容相同，不联网也能看。

电脑上已经装了 Python 3.11 或更新版本的话，也可以用源码，不用安装其他包。同一个 Releases 页面上的 Source code (zip) 是这个版本的源码，下载下来叫 `LyreBot-版本号.zip`；本页上方 Code → Download ZIP 给的是最新的改动，名字固定是 `LyreBot-main.zip`。

## 演奏

1. 双击 `LyreBot.vbs` 启动。LyreBot 会请求管理员权限，点「是」：游戏以管理员身份运行，LyreBot 也要这样，按键才送得进游戏。启动不了时，改为右键 `Start LyreBot.cmd`，选择「以管理员身份运行」，窗口里会显示报错。
2. 在列表里点一下曲名，选中这首曲子。
3. 双击曲名或点 <img src="assets/readme/play.png" alt="▶" height="22" align="absmiddle">，然后在 2 秒内切到游戏并打开琴，倒数结束时在前台的窗口就是演奏对象。也可以先在游戏里打开琴，再按 <kbd>F9</kbd>，立刻开始。
4. 按 <kbd>F8</kbd> 或切换到别的窗口，演奏就会停止。

游戏里没有反应时，可以试着把输入法切成英文。只要 LyreBot 开着，<kbd>F9</kbd> 在哪个窗口里按都算，所以别在打字的窗口里按。标题栏右上角那本打开的书 <img src="assets/readme/book.png" alt="快速开始" height="22" align="absmiddle"> 是「快速开始」，用六步小图把这些再讲一遍；把鼠标停在任何按钮上，都会显示它的用途。

停下的曲子会记下停在第几小节，再点 <img src="assets/readme/play.png" alt="▶" height="22" align="absmiddle"> 或按 <kbd>F9</kbd>，就从那一小节接着弹。<img src="assets/readme/restart.png" alt="↺" height="22" align="absmiddle"> 从头弹，<img src="assets/readme/next.png" alt="⏭" height="22" align="absmiddle"> 弹下一首；点一下或拖动进度条，则从选中的那一小节开始。

「速度」按比例加快或放慢整首曲子，可选 80% 到 200%，也可以点「自定义…」填 25% 到 300% 之间的数值。

速度旁边的选项决定一首弹完以后做什么。「单曲」就此停下；「单曲循环」「顺序演奏」「随机演奏」会一直弹到按 <kbd>F8</kbd> 或切换窗口为止，后两种在同一个播放列表里挑下一首。OST 和乐曲各是一个播放列表，未归类的曲谱只能单曲或单曲循环。

想一边弹一边看着 LyreBot，点标题栏上的图钉 <img src="assets/readme/pin.png" alt="窗口置顶" height="22" align="absmiddle">，窗口就一直盖在游戏上面，图钉变成 <img src="assets/readme/pinned.png" alt="取消置顶" height="22" align="absmiddle">，再点一次取消。游戏要用窗口化或无边框窗口；点置顶的 LyreBot 同样算切换窗口，演奏会停下。

## 曲目列表

列表里的曲目就是 `txt` 文件夹里的 `.txt` 曲谱，文件改动后列表会自动刷新。`txt/OST/地区名` 里的曲谱归到 OST 的对应地区，`txt/乐曲` 里的归到乐曲，其余都是未归类，显示在最上面。点 OST、乐曲或地区的名字展开或收起，用滚轮或方向键上下翻。

在列表右下方的搜索框 <img src="assets/readme/search.png" alt="搜索" height="22" align="absmiddle"> 里输入曲名中的字，按 <kbd>Enter</kbd> 跳到第一首名字里有这些字的曲子，再按一次跳到下一首。写错的曲谱前面有 <img src="assets/readme/warning.png" alt="⚠" height="22" align="absmiddle">，选中后底部会显示错在哪一行。

右键一首曲子，可以把它移到别的分类、导出成简谱或删除，选中后按 <kbd>Delete</kbd> 也是删除。删除之前会列出要删的文件，删掉的都进回收站；从 MIDI 或录音生成的曲谱，会连同 `midi` 文件夹里的那份 MIDI 和录音一起删。右键 OST、乐曲或地区名，会打开对应的文件夹。

## 试听

想检查一份曲谱，不用进游戏。选中一首曲子，点右上方垂下来的橙色书签 <img src="assets/readme/ribbon.png" alt="橙色书签" height="22" align="absmiddle">，纸页就翻到这首曲子的简谱；再点一次书签，翻回曲目。

在简谱页上点 <img src="assets/readme/play.png" alt="▶" height="22" align="absmiddle"> 开始听，点简谱上的任何一个音，就从那个音听起。点 <img src="assets/readme/halt.png" alt="■" height="22" align="absmiddle"> 或按 <kbd>F8</kbd> 停下，下次点 <img src="assets/readme/play.png" alt="▶" height="22" align="absmiddle"> 从停下的地方接着听。声音从电脑的扬声器出来，音色和游戏里的琴不一样，但每个音的音高和按下的时刻都和在游戏里弹的一样。正在响的音变成橙色，页面跟着往下翻。

左下角选音色。钢琴、竖琴、八音盒等十二种和诗琴一样，弹响以后声音自己慢慢消失；分隔线下面的圆号、长笛、风琴、弦乐，键按多久就响多久，用来听曲谱里写的时值对不对，想在晚风圆号这样按住才一直响的乐器上演奏，先用它们听一遍。音色选项右边的 <img src="assets/readme/grow.png" alt="放大" height="22" align="absmiddle"> 把窗口放大到一行四小节，再点一次（这时它是 <img src="assets/readme/shrink.png" alt="缩小" height="22" align="absmiddle">）缩回去。

## 修改曲谱

简谱页的橙色书签左边还垂着一条绿色书签 <img src="assets/readme/green.png" alt="绿色书签" height="22" align="absmiddle">。点它，翻到这首曲子的原文，也就是 `txt` 里那个文件，写在一张稿纸上。直接改，停手半秒 LyreBot 就按曲谱格式查一遍；有错时，那一行垫一层淡红，稿纸下方写着错在哪里。

左下角两个按钮是撤销 <img src="assets/readme/undo.png" alt="撤销" height="22" align="absmiddle">（<kbd>Ctrl</kbd>+<kbd>Z</kbd>）和保存 <img src="assets/readme/save.png" alt="保存" height="22" align="absmiddle">（<kbd>Ctrl</kbd>+<kbd>S</kbd>），同一行最右边的 <img src="assets/readme/guide.png" alt="?" height="22" align="absmiddle"> 打开一张曲谱格式速查卡，可以边看边写。有错时不能保存，也不能翻页；没有错时，翻页会自动保存。点绿色书签回到简谱，点橙色书签回曲目。

曲谱是普通的文本文件，一行一个小节，用键盘字母写音，用符号写时值，比如 `a-` 是中音 1 弹一拍，`|` 分开同时演奏的声部。完整的写法见 [曲谱格式](docs/曲谱格式.md)。

## 添加曲谱

除了手写，曲谱还可以由 LyreBot 生成，办法有下面三种。生成的曲谱放在 `txt` 里，属于未归类，右键选「移到…」可以归类。它们是自动编出来的，请先 [试听](#试听) 一遍，再按需修改。

### 从 MIDI 生成曲谱

把 `.mid` 文件放进 `midi` 文件夹，LyreBot 开着时一两秒后、没开时下次启动时，就会编配出「曲名-MIDI」的曲谱，并在列表里选中它。编配时会自动挑出旋律、移调并重写伴奏，和弦是按音高猜出来的，可能猜错。

已经有曲谱的 MIDI 不会再编配，所以手改过的曲谱不会被覆盖。想按 MIDI 从头再来，在列表里右键那首曲子，选「从 MIDI 重新编配」；新编的和现在的曲谱有不一样的小节时，会列出这些小节再问一次。

### 从录音生成曲谱

这一项要另外下载转录工具，LyreBot 没有自带：三个文件一共约 1.3 GB，其中 MuScriptor 模型只能用于非商业用途。一步一步的装法见 [从录音生成曲谱-安装说明](docs/从录音生成曲谱-安装说明.md)。

点 <img src="assets/readme/play.png" alt="▶" height="22" align="absmiddle"> 左边的 <img src="assets/readme/record.png" alt="●" height="22" align="absmiddle">，填上曲名，然后在别处播放想编配的音乐，视频网站、音乐软件、游戏里的背景音乐都可以。LyreBot 录的是电脑扬声器正在播放的声音，所以开始前先关掉其他声音。有声音时才开始录，点 <img src="assets/readme/recording.png" alt="■" height="22" align="absmiddle">、安静 5 秒或录满 10 分钟时结束，随后自动转成「曲名-录音」的曲谱。手头有音频文件的话，也可以直接放进 `midi` 文件夹：WAV 可以直接转，MP3、FLAC、M4A、OGG 需要电脑上装有 [ffmpeg](https://ffmpeg.org/)。

录音转出来的曲谱只求弹起来和原曲一样，节拍和小节线不一定规整。钢琴独奏转得最好，配器复杂的曲子（乐队、电子乐）只能当作手改的底稿。

转好以后，底部会显示这份曲谱和原曲的吻合度，曲谱开头也记着。诗琴只有白键，临时升降号多的曲子有不少音弹不出原样：吻合度在 80% 及以下的不太适合用诗琴弹，名字在列表里颜色变浅；81% 到 84% 的可能有些地方走样。

### 记录演奏

点 <img src="assets/readme/record.png" alt="●" height="22" align="absmiddle"> 左边的 <img src="assets/readme/keys.png" alt="键盘" height="22" align="absmiddle">，填上曲名，然后切到游戏，打开琴照常弹。弹完按 <kbd>F8</kbd>、切回 LyreBot 点 <img src="assets/readme/recording.png" alt="■" height="22" align="absmiddle">，或者 30 秒不弹，LyreBot 就把你按的琴键写成「曲名-演奏」的曲谱。写好后底部显示有百分之几的按键在 0.05 秒内照原样弹回，手越稳，写出来的曲谱越整齐。别的自动弹琴工具弹的曲子，同样能这样记成曲谱。

## 导出简谱

在列表里右键一首曲子，选「导出简谱」，就会在 `jianpu_output` 文件夹里生成同名的网页，并用浏览器打开。想要 PDF，在浏览器里打印，选「另存为 PDF」即可。录音编出来的和键盘记下来的曲谱，导出时节奏会整理得便于阅读，右上角有注明；曲谱本身不改，演奏仍照曲谱。

## 更多文档

这一页只讲怎么用。各项功能的细则和原理都在下面几份文档里。

- [曲谱格式](docs/曲谱格式.md)：手写和修改曲谱时查阅。
- [从录音生成曲谱-安装说明](docs/从录音生成曲谱-安装说明.md)：一步一步装好转录工具。
- [原理与开发记录](docs/原理与开发记录.md)：这一页没有展开的细则（什么时候编配、删除时一起删什么、记下哪些按键、各种时限），编配、转录、记录演奏和导出的原理，命令行用法，测试结果，代码结构。
- [编配曲谱的手动改动](docs/编配曲谱的手动改动.md)：由 MIDI 和录音编配的曲谱里，哪些地方后来手动改过。

## 曲谱来源

`txt` 文件夹里的曲谱，一部分转写自 <https://space.bilibili.com/76052941> 发布的诗琴简谱，一部分编配自 <https://space.bilibili.com/616803264> 发布的演奏录音，其余来自公开的音频和乐谱资源。乐曲和编曲归各自的作者所有。

## 许可证

代码采用 [MIT 许可证](LICENSE)。`txt` 里的曲谱不在此列。
