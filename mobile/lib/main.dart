import 'dart:async';
import 'dart:io';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:google_sign_in/google_sign_in.dart';
import 'package:open_filex/open_filex.dart';
import 'package:path_provider/path_provider.dart';
import 'package:url_launcher/url_launcher.dart';
import 'api.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const RsApp());
}

const violet = Color(0xff9382ff);
const features = <String, (String, IconData)>{
  'chat': ('AI Chat', Icons.auto_awesome),
  'image': ('Image Studio', Icons.landscape_outlined),
  'video': ('Video Studio', Icons.movie_creation_outlined),
  'voice': ('Voice Lab', Icons.graphic_eq),
  'code': ('Code Assistant', Icons.code),
  'pdf': ('PDF Assistant', Icons.picture_as_pdf_outlined),
  'search': ('Web Search', Icons.travel_explore),
  'vision': ('Image Understanding', Icons.visibility_outlined),
  'summary': ('Summarizer', Icons.short_text),
  'translate': ('Translator', Icons.translate),
  'document': ('Document Writer', Icons.article_outlined),
  'transcribe': ('Transcription', Icons.mic_none),
  'tts': ('Text to Speech', Icons.volume_up_outlined),
  'file': ('File Analysis', Icons.folder_open),
  'research': ('Research Assistant', Icons.science_outlined),
};
typedef Obj = Map<String, dynamic>;

class RsApp extends StatefulWidget {
  const RsApp({super.key});
  @override
  State<RsApp> createState() => _RsAppState();
}

class _RsAppState extends State<RsApp> {
  ThemeMode mode = ThemeMode.dark;
  ThemeData style(Brightness b) => ThemeData(
    useMaterial3: true,
    brightness: b,
    colorScheme: ColorScheme.fromSeed(seedColor: violet, brightness: b),
    scaffoldBackgroundColor: b == Brightness.dark
        ? const Color(0xff101116)
        : const Color(0xfff8f8fc),
    inputDecorationTheme: const InputDecorationTheme(
      border: OutlineInputBorder(),
    ),
  );
  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'RS AI',
    debugShowCheckedModeBanner: false,
    theme: style(Brightness.light),
    darkTheme: style(Brightness.dark),
    themeMode: mode,
    home: Workspace(
      onMode: (m) => setState(
        () => mode = m == 'light' ? ThemeMode.light : ThemeMode.dark,
      ),
      mode: mode,
    ),
  );
}

class Workspace extends StatefulWidget {
  final ValueChanged<String> onMode;
  final ThemeMode mode;
  const Workspace({required this.onMode, required this.mode, super.key});
  @override
  State<Workspace> createState() => _WorkspaceState();
}

class _WorkspaceState extends State<Workspace> {
  final api = Api(), draft = TextEditingController();
  Obj catalog = {}, me = {};
  List history = [], notices = [], payments = [], messages = [];
  String page = 'Workspace',
      tool = 'chat',
      model = '',
      thread = '',
      fileId = '',
      fileName = '',
      interval = 'month',
      status = '';
  bool busy = false, boot = true;
  @override
  void initState() {
    super.initState();
    unawaited(init());
  }

  static const links = MethodChannel('ai.rs.workspace/link');
  @override
  void dispose() {
    links.setMethodCallHandler(null);
    draft.dispose();
    super.dispose();
  }

  Future<void> init() async {
    try {
      await api.init();
      widget.onMode(await api.storage.read(key: 'theme') ?? 'dark');
      links.setMethodCallHandler((call) async {
        if (call.method == 'connect' && call.arguments is String && mounted)
          await confirmConnection(call.arguments as String);
      });
      final incoming = await links.invokeMethod<String>('initialOrigin');
      if (incoming != null && mounted) {
        await confirmConnection(incoming);
      } else if (api.origin.isNotEmpty) {
        await refresh();
      }
    } catch (e) {
      status = e.toString();
    } finally {
      if (mounted) setState(() => boot = false);
    }
  }

  Future<void> confirmConnection(String input) async {
    final origin = validatedOrigin(input);
    if (!mounted) return;
    final accept = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Connect this device?'),
        content: Text(
          'Only connect a server you trust. Switching servers signs out your current session.\n\n$origin',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c, false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(c, true),
            child: const Text('Connect'),
          ),
        ],
      ),
    );
    if (accept == true) {
      await api.connect(origin);
      me = {};
      messages = [];
      notices = [];
      history = [];
      payments = [];
      thread = '';
      fileId = '';
      fileName = '';
      catalog = {};
      await refresh();
      status = '';
    }
  }

  Future<void> refresh() async {
    catalog = await api.get('/catalog');
    if (api.token.isNotEmpty) {
      try {
        me = await api.get('/me');
        widget.onMode(me['theme'] ?? 'dark');
        history = await api.get('/threads');
      } on ApiError catch (e) {
        if (e.status != 401) rethrow;
        await api.session('');
        me = {};
        history = [];
      }
    }
    if (mounted) setState(() {});
  }

  Future<void> run(Future<void> Function() f) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      await f();
    } catch (e) {
      if (mounted)
        ScaffoldMessenger.of(
          context,
        ).showSnackBar(SnackBar(content: Text(e.toString())));
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> connect() async {
    final value = await textDialog(
      'Connect your workspace',
      'HTTPS address of your deployed RS AI web application',
      api.origin,
    );
    if (value != null) {
      await api.connect(value);
      me = {};
      history = [];
      messages = [];
      notices = [];
      payments = [];
      thread = '';
      fileId = '';
      fileName = '';
      catalog = {};
      await refresh();
      status = '';
    }
  }

  Future<String?> textDialog(String title, String hint, String initial) async {
    var value = initial;
    return showDialog<String>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text(title),
        content: TextFormField(
          initialValue: initial,
          onChanged: (v) => value = v,
          decoration: InputDecoration(helperText: hint, helperMaxLines: 3),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(c, value),
            child: const Text('Save'),
          ),
        ],
      ),
    );
  }

  Future<bool> authorize() async {
    if (api.origin.isEmpty) await connect();
    if (api.origin.isEmpty) return false;
    if (api.token.isNotEmpty) return true;
    if (!mounted) return false;
    final result = await showDialog<Obj>(
      context: context,
      builder: (_) =>
          AuthDialog(api: api, google: catalog['google_client_id'] ?? ''),
    );
    if (result == null) return false;
    await api.session(result['token']);
    await refresh();
    return true;
  }

  Future<void> choosePage(String next) async {
    if (['Library', 'Inbox', 'Credits & plans'].contains(next)) {
      if (!await authorize()) return;
      await refresh();
      if (next == 'Inbox') notices = await api.get('/notifications');
      if (next == 'Credits & plans')
        payments = await api.get('/billing/orders');
    }
    if (mounted) setState(() => page = next);
  }

  void studio(String id) {
    setState(() {
      page = 'Studio';
      tool = id;
      model = '';
      thread = '';
      messages = [];
      fileId = '';
      fileName = '';
      draft.clear();
      status = '';
    });
  }

  Future<void> attach() async {
    if (!await authorize()) return;
    final r = await FilePicker.platform.pickFiles();
    if (r == null) return;
    final f = r.files.single;
    if (f.size > 8 * 1024 * 1024 || f.path == null)
      throw ApiError(413, 'Choose a local file under 8 MB.');
    final a = await api.upload(f.name, await File(f.path!).readAsBytes());
    setState(() {
      fileId = a['id'];
      fileName = f.name;
    });
  }

  Future<void> send() async {
    final text = draft.text.trim();
    if (text.isEmpty) throw ApiError(400, 'Add a prompt first.');
    if (!await authorize()) return;
    final op = await api.operation('/jobs', {
      'tool': tool,
      'prompt': text,
      if (model != '') 'model_id': model,
      if (thread != '') 'thread_id': thread,
      if (fileId != '') 'attachment_id': fileId,
    });
    final id = op['id'];
    thread = op['thread_id'];
    draft.clear();
    fileId = '';
    fileName = '';
    for (var i = 0; i < 360; i++) {
      if (!mounted) return;
      final j = await api.get('/jobs/$id');
      setState(() => status = '${j['status']} • ${features[tool]!.$1}');
      if (['succeeded', 'failed'].contains(j['status'])) {
        messages = (await api.get('/threads/$thread'))['messages'];
        status = j['error'] ?? '';
        await refresh();
        return;
      }
      await Future<void>.delayed(const Duration(seconds: 2));
    }
    status = 'Still processing. Reopen this conversation from your Library.';
  }

  Future<void> openFile(Obj m) async {
    final b = await api.artifact(m['file_id']);
    final tmp = await getTemporaryDirectory();
    final name = (m['file_name'] as String? ?? 'output.bin').replaceAll(
      RegExp(r'[^\w.\-]'),
      '_',
    );
    final f = File('${tmp.path}/${m['file_id']}-$name');
    await f.writeAsBytes(b);
    final r = await OpenFilex.open(f.path);
    if (r.type != ResultType.done) throw ApiError(0, r.message);
  }

  Widget action(String label, IconData icon, VoidCallback fn) =>
      OutlinedButton.icon(
        onPressed: busy ? null : fn,
        icon: Icon(icon, size: 18),
        label: Text(label),
      );
  Widget title(String label) => Padding(
    padding: const EdgeInsets.only(top: 16, bottom: 12),
    child: Text(
      label,
      style: Theme.of(
        context,
      ).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.w700),
    ),
  );
  Widget tile(String label, String sub, IconData icon, VoidCallback fn) => Card(
    child: ListTile(
      leading: Icon(icon, color: violet),
      title: Text(label),
      subtitle: Text(sub, maxLines: 2, overflow: TextOverflow.ellipsis),
      trailing: const Icon(Icons.chevron_right, size: 18),
      onTap: busy ? null : fn,
    ),
  );
  Widget tools(Iterable<String> ids) => LayoutBuilder(
    builder: (c, k) => GridView.count(
      shrinkWrap: true,
      physics: const NeverScrollableScrollPhysics(),
      crossAxisCount: k.maxWidth > 650 ? 4 : 2,
      childAspectRatio: 1.9,
      mainAxisSpacing: 8,
      crossAxisSpacing: 8,
      children: [
        for (final id in ids)
          Card(
            margin: EdgeInsets.zero,
            child: InkWell(
              onTap: busy ? null : () => studio(id),
              borderRadius: BorderRadius.circular(12),
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisAlignment: MainAxisAlignment.spaceBetween,
                  children: [
                    Icon(features[id]!.$2, color: violet),
                    Text(
                      features[id]!.$1,
                      style: const TextStyle(fontWeight: FontWeight.w600),
                    ),
                  ],
                ),
              ),
            ),
          ),
      ],
    ),
  );
  Widget creativeCards() => LayoutBuilder(
    builder: (c, k) => GridView.count(
      shrinkWrap: true,
      physics: const NeverScrollableScrollPhysics(),
      crossAxisCount: k.maxWidth > 700 ? 4 : 2,
      childAspectRatio: 1.5,
      mainAxisSpacing: 9,
      crossAxisSpacing: 9,
      children: [
        for (final id in ['image', 'video', 'voice', 'code'])
          Card(
            clipBehavior: Clip.antiAlias,
            margin: EdgeInsets.zero,
            child: InkWell(
              onTap: busy ? null : () => studio(id),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Expanded(
                    child: Image.asset('assets/$id.webp', fit: BoxFit.cover),
                  ),
                  Padding(
                    padding: const EdgeInsets.all(9),
                    child: Text(
                      features[id]!.$1,
                      style: const TextStyle(
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
      ],
    ),
  );
  List<Widget> home() => [
    Container(
      padding: const EdgeInsets.all(24),
      height: 190,
      alignment: Alignment.bottomLeft,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(20),
        image: const DecorationImage(
          image: AssetImage('assets/orbit.jpg'),
          fit: BoxFit.cover,
          alignment: Alignment.centerRight,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisAlignment: MainAxisAlignment.end,
        children: [
          const Text(
            'RS AI  /  INTELLIGENCE SUITE',
            style: TextStyle(
              fontSize: 10,
              letterSpacing: 2,
              color: Colors.white70,
            ),
          ),
          const SizedBox(height: 8),
          const Text(
            'Beyond Intelligence.',
            style: TextStyle(
              color: Colors.white,
              fontSize: 28,
              fontWeight: FontWeight.bold,
            ),
          ),
          const SizedBox(height: 12),
          FilledButton.icon(
            onPressed: () => studio('chat'),
            icon: const Icon(Icons.add_comment_outlined, size: 18),
            label: const Text('Start a conversation'),
          ),
        ],
      ),
    ),
    title('Creative studio'),
    creativeCards(),
    title('Workspace'),
    tile(
      'All AI tools',
      'Chat, create, analyze, and research',
      Icons.apps,
      () => setState(() => page = 'Tools'),
    ),
    tile(
      'Credits & plans',
      me.isEmpty
          ? 'Manage your subscription'
          : '${me['balance']} available credits',
      Icons.bolt,
      () => run(() => choosePage('Credits & plans')),
    ),
    if (api.origin.isEmpty)
      tile(
        'Connect server',
        'Use the same HTTPS address as your web workspace.',
        Icons.link,
        () => run(connect),
      ),
    if (status != '') Text(status),
  ];
  List<Widget> composer() {
    final models = (catalog['models'] as List? ?? [])
        .where(
          (m) => (m['tools'] as List).contains(tool) && m['enabled'] == true,
        )
        .toList();
    return [
      title(features[tool]!.$1),
      Text('Results and history are shared across your devices.'),
      const SizedBox(height: 18),
      DropdownButtonFormField<String>(
        initialValue: model.isEmpty ? null : model,
        decoration: const InputDecoration(labelText: 'AI model'),
        hint: const Text('Auto routing'),
        items: [
          const DropdownMenuItem(value: '', child: Text('Auto routing')),
          for (final m in models)
            DropdownMenuItem(
              value: m['id'] as String,
              child: Text('${m['name']} · ${m['credits']} cr'),
            ),
        ],
        onChanged: busy ? null : (v) => setState(() => model = v ?? ''),
      ),
      for (final m in messages)
        Card(
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  m['role'] == 'user' ? 'YOU' : 'RS AI',
                  style: const TextStyle(
                    color: violet,
                    letterSpacing: 1.5,
                    fontSize: 11,
                  ),
                ),
                const SizedBox(height: 8),
                SelectableText(m['content']),
                if (m['file_id'] != null)
                  action(
                    'Open output',
                    Icons.download,
                    () => run(() => openFile(Map<String, dynamic>.from(m))),
                  ),
              ],
            ),
          ),
        ),
      const SizedBox(height: 16),
      TextField(
        controller: draft,
        maxLines: 4,
        maxLength: 12000,
        decoration: const InputDecoration(
          labelText: 'Your prompt',
          alignLabelWithHint: true,
          hintText: 'What would you like to create?',
        ),
      ),
      if (fileName != '') Text(fileName),
      Wrap(
        spacing: 8,
        children: [
          action('Attach', Icons.attach_file, () => run(attach)),
          FilledButton.icon(
            onPressed: busy ? null : () => run(send),
            icon: const Icon(Icons.arrow_upward),
            label: const Text('Generate'),
          ),
        ],
      ),
      if (status != '')
        Padding(padding: const EdgeInsets.only(top: 16), child: Text(status)),
    ];
  }

  Future<void> buy(String id) async {
    final order = await api.operation('/billing/orders', {'plan_id': id});
    final u = Uri.parse('${api.origin}${order['checkout_path']}');
    if (!await launchUrl(u, mode: LaunchMode.externalApplication))
      throw ApiError(0, 'Could not open hosted checkout.');
    payments = await api.get('/billing/orders');
  }

  List<Widget> content() {
    switch (page) {
      case 'Studio':
        return composer();
      case 'Tools':
        return [title('All tools'), tools(features.keys)];
      case 'Library':
        return [
          title('Your library'),
          if (history.isEmpty)
            const Text(
              'Your conversations will appear here after your first request.',
            ),
          for (final t in history)
            tile(
              t['title'],
              t['tool'],
              Icons.chat_bubble_outline,
              () => run(() async {
                final data = await api.get('/threads/${t['id']}');
                studio(t['tool']);
                thread = t['id'];
                messages = data['messages'];
              }),
            ),
        ];
      case 'Inbox':
        return [
          title('Notifications'),
          if (notices.isEmpty) const Text('You are all caught up.'),
          for (final n in notices)
            tile(
              n['title'],
              n['body'],
              Icons.notifications_none,
              () => run(() async {
                await api.post('/notifications/${n['id']}/read', {});
                notices = await api.get('/notifications');
              }),
            ),
        ];
      case 'Credits & plans':
        return [
          title('${me['balance']} credits'),
          Text('Current plan: ${me['plan'] ?? 'Free workspace'}'),
          const SizedBox(height: 14),
          SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'month', label: Text('Monthly')),
              ButtonSegment(value: 'year', label: Text('Yearly')),
              ButtonSegment(value: 'pack', label: Text('Packs')),
            ],
            selected: {interval},
            onSelectionChanged: (v) => setState(() => interval = v.first),
          ),
          for (final p in catalog['plans'] ?? [])
            if (p['interval'] == interval)
              tile(
                p['name'],
                '${p['currency']} ${(p['price_minor'] / 100).toStringAsFixed(2)} · ${p['credits']} credits',
                Icons.bolt,
                () => run(() => buy(p['id'])),
              ),
          if (catalog['billing_available'] != true)
            const Text('Checkout needs merchant configuration.'),
          title('Payment history'),
          if (payments.isEmpty) const Text('No payments yet.'),
          for (final p in payments)
            ListTile(
              title: Text(p['name']),
              subtitle: Text(
                '${p['currency']} ${(p['amount_minor'] / 100).toStringAsFixed(2)} · ${p['status']}',
              ),
            ),
        ];
      case 'Settings':
        return [
          title('Workspace settings'),
          tile(
            'Server address',
            api.origin.isEmpty ? 'Not connected' : api.origin,
            Icons.link,
            () => run(connect),
          ),
          tile(
            me['name'] ?? 'Sign in',
            me['email'] ?? 'Sync with your RS AI account',
            Icons.person_outline,
            () => run(() async {
              if (me.isEmpty) {
                await authorize();
              } else {
                final n = await textDialog(
                  'Profile',
                  'Display name',
                  me['name'],
                );
                if (n != null) {
                  await api.post('/me/preferences', {'name': n});
                  await refresh();
                }
              }
            }),
          ),
          SwitchListTile(
            title: const Text('Light appearance'),
            value: widget.mode == ThemeMode.light,
            onChanged: busy
                ? null
                : (b) => run(() async {
                    final mode = b ? 'light' : 'dark';
                    if (me.isNotEmpty)
                      await api.post('/me/preferences', {'theme': mode});
                    await api.storage.write(key: 'theme', value: mode);
                    widget.onMode(mode);
                  }),
          ),
          if (me.isNotEmpty)
            action(
              'Sign out',
              Icons.logout,
              () => run(() async {
                await api.post('/auth/logout', {});
                await api.session('');
                me = {};
                messages = [];
                history = [];
                notices = [];
                payments = [];
                thread = '';
              }),
            ),
          const SizedBox(height: 20),
          const Text('RS AI  /  Beyond Intelligence.'),
        ];
      default:
        return home();
    }
  }

  @override
  Widget build(BuildContext context) {
    final nav = ['Workspace', 'Tools', 'Library', 'Inbox', 'Settings'];
    final icons = [
      Icons.space_dashboard_outlined,
      Icons.apps,
      Icons.history,
      Icons.notifications_none,
      Icons.settings_outlined,
    ];
    return Scaffold(
      appBar: AppBar(
        title: Row(
          children: [
            Image.asset('assets/mark.png', width: 30),
            const SizedBox(width: 10),
            const Text('RS AI', style: TextStyle(fontWeight: FontWeight.bold)),
            const SizedBox(width: 12),
            Flexible(
              child: Text(
                '/ $page',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ),
          ],
        ),
        actions: [
          IconButton(
            tooltip: 'Account',
            icon: const Icon(Icons.account_circle_outlined),
            onPressed: busy ? null : () => run(() => choosePage('Settings')),
          ),
        ],
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: nav.contains(page) ? nav.indexOf(page) : 1,
        onDestinationSelected: (i) => run(() => choosePage(nav[i])),
        destinations: [
          for (var i = 0; i < nav.length; i++)
            NavigationDestination(icon: Icon(icons[i]), label: nav[i]),
        ],
      ),
      body: SafeArea(
        child: Column(
          children: [
            if (busy || boot) const LinearProgressIndicator(minHeight: 2),
            Expanded(
              child: boot
                  ? const Center(child: CircularProgressIndicator())
                  : RefreshIndicator(
                      onRefresh: () => run(refresh),
                      child: ListView(
                        padding: const EdgeInsets.all(18),
                        children: [
                          Align(
                            alignment: Alignment.topCenter,
                            child: ConstrainedBox(
                              constraints: const BoxConstraints(maxWidth: 1000),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: content(),
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
            ),
          ],
        ),
      ),
    );
  }
}

class AuthDialog extends StatefulWidget {
  final Api api;
  final String google;
  const AuthDialog({super.key, required this.api, required this.google});
  @override
  State<AuthDialog> createState() => _AuthDialogState();
}

class _AuthDialogState extends State<AuthDialog> {
  bool register = false, working = false;
  String name = '', email = '', password = '', otp = '', error = '';
  Future<void> submit(bool google) async {
    setState(() {
      error = '';
      working = true;
    });
    try {
      dynamic r;
      if (google) {
        final acct = await GoogleSignIn(
          serverClientId: widget.google,
          scopes: ['email'],
        ).signIn();
        if (acct == null) return;
        final a = await acct.authentication;
        r = await widget.api.post('/auth/google', {'id_token': a.idToken});
      } else {
        r = await widget.api.post('/auth/${register ? 'register' : 'login'}', {
          'email': email,
          'password': password,
          if (register) 'name': name,
          if (!register && otp != '') 'otp': otp,
        });
      }
      if (mounted) Navigator.pop(context, Map<String, dynamic>.from(r));
    } catch (e) {
      if (mounted) setState(() => error = e.toString());
    } finally {
      if (mounted) setState(() => working = false);
    }
  }

  @override
  Widget build(BuildContext c) => AlertDialog(
    title: Text(register ? 'Create your account' : 'Welcome back'),
    content: SingleChildScrollView(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (register)
            TextField(
              decoration: const InputDecoration(labelText: 'Display name'),
              onChanged: (s) => name = s,
            ),
          const SizedBox(height: 8),
          TextField(
            keyboardType: TextInputType.emailAddress,
            decoration: const InputDecoration(labelText: 'Email'),
            onChanged: (s) => email = s,
          ),
          const SizedBox(height: 8),
          TextField(
            obscureText: true,
            decoration: const InputDecoration(
              labelText: 'Password (12+ characters)',
            ),
            onChanged: (s) => password = s,
          ),
          if (!register)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: TextField(
                decoration: const InputDecoration(
                  labelText: 'Admin MFA, if required',
                ),
                onChanged: (s) => otp = s,
              ),
            ),
          if (error != '')
            Text(error, style: TextStyle(color: Theme.of(c).colorScheme.error)),
          TextButton(
            onPressed: working
                ? null
                : () => setState(() => register = !register),
            child: Text(
              register ? 'Already registered? Sign in' : 'Create an account',
            ),
          ),
          if (widget.google != '')
            TextButton(
              onPressed: working ? null : () => submit(true),
              child: const Text('Continue with Google'),
            ),
        ],
      ),
    ),
    actions: [
      TextButton(
        onPressed: working ? null : () => Navigator.pop(c),
        child: const Text('Cancel'),
      ),
      FilledButton(
        onPressed: working ? null : () => submit(false),
        child: Text(
          working
              ? 'Please wait…'
              : register
              ? 'Register'
              : 'Sign in',
        ),
      ),
    ],
  );
}
