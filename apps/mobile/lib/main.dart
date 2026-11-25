import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

void main() => runApp(const CompanionApp());

class CompanionApp extends StatefulWidget {
  const CompanionApp({super.key});

  @override
  State<CompanionApp> createState() => _CompanionAppState();
}

class _CompanionAppState extends State<CompanionApp> {
  final TextEditingController _baseController =
      TextEditingController(text: 'http://10.0.2.2:8787');
  final TextEditingController _codeController = TextEditingController();
  final TextEditingController _messageController = TextEditingController();

  String? _token;
  Map<String, dynamic> _state = {
    'tasks': <dynamic>[],
    'approvals': <dynamic>[],
    'notifications': <dynamic>[],
  };
  int _tab = 0;
  String? _error;
  bool _busy = false;
  Timer? _poller;

  @override
  void initState() {
    super.initState();
    _restore();
  }

  @override
  void dispose() {
    _poller?.cancel();
    _baseController.dispose();
    _codeController.dispose();
    _messageController.dispose();
    super.dispose();
  }

  Future<void> _restore() async {
    final prefs = await SharedPreferences.getInstance();
    final token = prefs.getString('device_token');
    final base = prefs.getString('base_url');
    if (base != null && base.isNotEmpty) _baseController.text = base;
    if (token != null) {
      setState(() => _token = token);
      _startPolling();
    }
  }

  String get _base => _baseController.text.trim().replaceAll(RegExp(r'/+$'), '');

  Future<dynamic> _request(
    String method,
    String path, {
    Map<String, dynamic>? body,
    bool authenticated = true,
  }) async {
    final headers = <String, String>{'Content-Type': 'application/json'};
    if (authenticated && _token != null) {
      headers['device_token'] = _token!;
    }
    final uri = Uri.parse('$_base$path');
    final http.Response response;
    if (method == 'POST') {
      response = await http.post(uri, headers: headers, body: jsonEncode(body ?? {}));
    } else {
      response = await http.get(uri, headers: headers);
    }
    if (response.statusCode != 200) {
      throw Exception('Bridge returned ${response.statusCode}: ${response.body}');
    }
    return jsonDecode(response.body);
  }

  void _startPolling() {
    _poller?.cancel();
    _poller = Timer.periodic(const Duration(seconds: 3), (_) => _refresh());
    _refresh();
  }

  Future<void> _refresh() async {
    if (_token == null) return;
    try {
      final state = await _request('GET', '/mobile/state');
      if (mounted) setState(() => _state = state as Map<String, dynamic>);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    }
  }

  Future<void> _pair() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final result = await _request(
        'POST',
        '/mobile/pair',
        body: {'code': _codeController.text.trim(), 'name': 'Flutter phone'},
        authenticated: false,
      ) as Map<String, dynamic>;
      final token = result['deviceToken'] as String;
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString('device_token', token);
      await prefs.setString('base_url', _base);
      setState(() => _token = token);
      _startPolling();
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      setState(() => _busy = false);
    }
  }

  Future<void> _sendTask() async {
    final message = _messageController.text.trim();
    if (message.isEmpty) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _request('POST', '/mobile/tasks', body: {'message': message});
      _messageController.clear();
      await _refresh();
    } catch (e) {
      setState(() => _error = e.toString());
    } finally {
      setState(() => _busy = false);
    }
  }

  Future<void> _decide(String id, bool approved) async {
    try {
      await _request(
        'POST',
        '/mobile/approvals/$id',
        body: {'approved': approved, 'remember': false},
      );
      await _refresh();
    } catch (e) {
      setState(() => _error = e.toString());
    }
  }

  Widget _pairingView() {
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Icon(Icons.link, size: 48, color: Colors.indigo),
            const SizedBox(height: 16),
            const Text('Pair with your desktop',
                style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
            const SizedBox(height: 8),
            const Text('Enter the 6-character code shown in the desktop app.'),
            const SizedBox(height: 24),
            TextField(
              controller: _baseController,
              decoration: const InputDecoration(
                labelText: 'Desktop bridge URL',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _codeController,
              textCapitalization: TextCapitalization.characters,
              decoration: const InputDecoration(
                labelText: 'Pairing code',
                border: OutlineInputBorder(),
              ),
            ),
            const SizedBox(height: 16),
            FilledButton(
              onPressed: _busy ? null : _pair,
              child: Text(_busy ? 'Pairing…' : 'Pair'),
            ),
            if (_error != null)
              Padding(
                padding: const EdgeInsets.only(top: 16),
                child: Text(_error!, style: const TextStyle(color: Colors.red)),
              ),
          ],
        ),
      ),
    );
  }

  Widget _taskList() {
    final tasks = (_state['tasks'] as List?) ?? [];
    if (tasks.isEmpty) return const Center(child: Text('No tasks yet.'));
    return ListView.builder(
      itemCount: tasks.length,
      itemBuilder: (context, index) {
        final task = tasks[index] as Map<String, dynamic>;
        return ListTile(
          title: Text('${task['message']}'),
          subtitle: Text('${task['status']} · ${task['result'] ?? ''}'),
        );
      },
    );
  }

  Widget _approvalList() {
    final approvals = (_state['approvals'] as List?) ?? [];
    if (approvals.isEmpty) {
      return const Center(child: Text('No pending approvals.'));
    }
    return ListView.builder(
      itemCount: approvals.length,
      itemBuilder: (context, index) {
        final approval = approvals[index] as Map<String, dynamic>;
        return Card(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('${approval['tool']}',
                    style: const TextStyle(fontWeight: FontWeight.bold)),
                Text('${approval['args']}'),
                Row(
                  children: [
                    TextButton(
                      onPressed: () => _decide('${approval['id']}', true),
                      child: const Text('Approve'),
                    ),
                    TextButton(
                      onPressed: () => _decide('${approval['id']}', false),
                      child: const Text('Deny'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _notificationList() {
    final notes = (_state['notifications'] as List?) ?? [];
    if (notes.isEmpty) return const Center(child: Text('No notifications.'));
    return ListView.builder(
      itemCount: notes.length,
      itemBuilder: (context, index) {
        final note = notes[index] as Map<String, dynamic>;
        return ListTile(
          leading: const Icon(Icons.notifications_none),
          title: Text('${note['title']}'),
          subtitle: Text('${note['body']}'),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    if (_token == null) {
      return MaterialApp(
        home: Scaffold(appBar: AppBar(title: const Text('Companion Mobile')), body: _pairingView()),
      );
    }

    final views = [_taskList(), _approvalList(), _notificationList()];
    return MaterialApp(
      home: Scaffold(
        appBar: AppBar(
          title: const Text('Companion Mobile'),
          actions: [
            IconButton(
              tooltip: 'Unpair',
              onPressed: () async {
                final prefs = await SharedPreferences.getInstance();
                await prefs.remove('device_token');
                _poller?.cancel();
                setState(() => _token = null);
              },
              icon: const Icon(Icons.link_off),
            ),
          ],
        ),
        body: Column(
          children: [
            if (_error != null)
              Padding(
                padding: const EdgeInsets.all(8),
                child: Text(_error!, style: const TextStyle(color: Colors.red)),
              ),
            Padding(
              padding: const EdgeInsets.all(12),
              child: Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _messageController,
                      decoration: const InputDecoration(
                        labelText: 'Send a task to desktop',
                        border: OutlineInputBorder(),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  FilledButton(
                    onPressed: _busy ? null : _sendTask,
                    child: const Icon(Icons.send),
                  ),
                ],
              ),
            ),
            Expanded(child: views[_tab]),
          ],
        ),
        bottomNavigationBar: NavigationBar(
          selectedIndex: _tab,
          onDestinationSelected: (value) => setState(() => _tab = value),
          destinations: const [
            NavigationDestination(icon: Icon(Icons.task), label: 'Tasks'),
            NavigationDestination(icon: Icon(Icons.approval), label: 'Approvals'),
            NavigationDestination(
                icon: Icon(Icons.notifications), label: 'Alerts'),
          ],
        ),
      ),
    );
  }
}
