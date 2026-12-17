import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;
import 'package:intl/intl.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';

class QuarterReviewDialog extends ConsumerStatefulWidget {
  const QuarterReviewDialog({super.key, required this.sessionKey});
  final String sessionKey;
  @override
  ConsumerState<QuarterReviewDialog> createState() => _ReviewState();
}

class _ReviewState extends ConsumerState<QuarterReviewDialog> {
  final note = TextEditingController();
  final endpoint = Uri.base.resolve('/_aveli/quarter-exercise?view=review');
  String? date, result, revision, message;
  bool busy = true, editable = false;

  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    note.dispose();
    super.dispose();
  }

  bool get same =>
      mounted &&
      ref.read(authSessionScopeProvider).cacheKey == widget.sessionKey;

  Future<Map<String, String>> headers() async {
    if (!same) throw StateError('session ended');
    final token = await ref.read(authRepositoryProvider).currentToken();
    if (!same || token == null) throw StateError('session ended');
    return {
      'Authorization': 'Bearer $token',
      'Content-Type': 'application/json',
    };
  }

  Future<void> load() async {
    setState(() {
      busy = true;
      editable = false;
      message = null;
    });
    try {
      final response = await http.get(endpoint, headers: await headers());
      if (response.statusCode != 200) throw StateError('unavailable');
      if (!same) return;
      final data = jsonDecode(utf8.decode(response.bodyBytes)) as Map;
      final review = data['review'] as Map?;
      setState(() {
        revision = data['revision'] as String?;
        date = review?['date'] as String?;
        result = review?['result'] as String?;
        note.text = review?['note'] as String? ?? '';
        editable = true;
        if (review != null) message = 'Din sparade avstämning visas.';
      });
    } catch (_) {
      if (same) {
        setState(
          () => message =
              'Avstämningen kunde inte läsas. Stäng och öppna den igen.',
        );
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> save() async {
    if (date == null || result == null || note.text.trim().isEmpty) {
      setState(
        () => message =
            'Välj kontrolldatum och resultat och skriv din bedömning.',
      );
      return;
    }
    setState(() {
      busy = true;
      message = null;
    });
    try {
      final response = await http.put(
        endpoint,
        headers: await headers(),
        body: jsonEncode({
          'date': date,
          'result': result,
          'note': note.text.trim(),
          'revision': revision,
        }),
      );
      if (!same) return;
      if (response.statusCode == 409) {
        setState(() {
          editable = false;
          message =
              'En nyare version finns. Stäng och öppna avstämningen igen.';
        });
        return;
      }
      if (response.statusCode != 200) throw StateError('not saved');
      final saved = jsonDecode(utf8.decode(response.bodyBytes)) as Map;
      setState(() {
        revision = saved['revision'] as String;
        message = 'Sparad för B-01 med kontrolldatum $date.';
      });
    } catch (_) {
      if (same) {
        setState(
          () => message =
              'Sparandet kunde inte bekräftas. Öppna avstämningen igen för att kontrollera.',
        );
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> chooseDate() async {
    final now = DateTime.now();
    final selected = await showDatePicker(
      context: context,
      initialDate: DateTime.tryParse(date ?? '') ?? now,
      firstDate: DateTime(2026),
      lastDate: now,
    );
    if (selected != null && same) {
      setState(() => date = DateFormat('yyyy-MM-dd').format(selected));
    }
  }

  @override
  Widget build(BuildContext context) {
    final authorized =
        ref.watch(authSessionScopeProvider).cacheKey == widget.sessionKey;
    final enabled = authorized && !busy && editable;
    return AlertDialog(
      backgroundColor: Theme.of(context).colorScheme.surface,
      surfaceTintColor: Colors.transparent,
      scrollable: true,
      title: const Text('Min avstämning'),
      content: SizedBox(
        width: 480,
        child: !authorized
            ? const Text('Sessionen har avslutats.')
            : Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Text('Övning B-01 · januari–juni 2026'),
                  const SizedBox(height: 12),
                  OutlinedButton.icon(
                    onPressed: enabled ? chooseDate : null,
                    icon: const Icon(Icons.calendar_today_outlined),
                    label: Text(date ?? 'Välj kontrolldatum'),
                  ),
                  DropdownButtonFormField<String>(
                    key: ValueKey(result),
                    initialValue: result,
                    decoration: const InputDecoration(
                      labelText: 'Min bedömning',
                    ),
                    items: const [
                      DropdownMenuItem(
                        value: 'matches',
                        child: Text('Stämmer'),
                      ),
                      DropdownMenuItem(
                        value: 'discrepancy',
                        child: Text('Behöver följas upp'),
                      ),
                    ],
                    onChanged: enabled
                        ? (v) => setState(() => result = v)
                        : null,
                  ),
                  const SizedBox(height: 12),
                  TextField(
                    controller: note,
                    enabled: enabled,
                    minLines: 3,
                    maxLines: 5,
                    maxLength: 1000,
                    decoration: const InputDecoration(
                      labelText: 'Vad visade din kontroll?',
                      helperText:
                          'Ange skillnader och vad återbetalningen betyder. Vid avvikelse, ange underlag, belopp och vem som följer upp.',
                      helperMaxLines: 4,
                    ),
                  ),
                  if (busy) const LinearProgressIndicator(),
                  if (message != null)
                    Semantics(liveRegion: true, child: Text(message!)),
                ],
              ),
      ),
      actions: [
        TextButton(
          onPressed: busy ? null : () => Navigator.pop(context),
          child: const Text('Stäng'),
        ),
        FilledButton(
          onPressed: enabled ? save : null,
          child: const Text('Spara avstämning'),
        ),
      ],
    );
  }
}
