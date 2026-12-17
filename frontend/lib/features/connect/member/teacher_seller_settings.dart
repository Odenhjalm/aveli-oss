import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'connect_account_models.dart';
import 'connect_account_providers.dart';
import 'connect_account_step.dart';

class TeacherSellerSettings extends ConsumerStatefulWidget {
  const TeacherSellerSettings({
    super.key,
    required this.subjectId,
    this.returned = false,
  });
  final String subjectId;
  final bool returned;
  @override
  ConsumerState<TeacherSellerSettings> createState() =>
      _TeacherSellerSettingsState();
}

class _TeacherSellerSettingsState extends ConsumerState<TeacherSellerSettings> {
  SurfaceTextBundle _texts = SurfaceTextBundle.empty;
  ConnectAccountStep? _step;
  bool _busy = false, _failed = false, _hidden = false, _refreshed = false;
  String? _pendingRefresh;
  @override
  void initState() {
    super.initState();
    Future.microtask(_read);
  }

  Future<void> _read() async {
    if (_busy || !mounted) return;
    setState(() {
      _busy = true;
      _failed = false;
    });
    try {
      final repo = ref.read(connectAccountRepositoryProvider);
      if (_texts.isEmpty) {
        final texts = await repo.bootstrap();
        if (!mounted) return;
        _texts = texts;
      }
      if (widget.returned && !_refreshed) {
        if (_pendingRefresh != null) {
          try {
            final receipt = await repo.command(_pendingRefresh!);
            if (!mounted) return;
            if (receipt.commandId != _pendingRefresh ||
                receipt.kind != 'account_step') {
              throw StateError('Unexpected status receipt');
            }
            _refreshed = true;
          } on ConnectRefusal catch (error) {
            if (error.code != 'connect_command_not_found') rethrow;
          }
        }
        if (!_refreshed) {
          _pendingRefresh ??= const Uuid().v4();
          await repo.refreshStatus(
            context: 'teacher_settings',
            contextRef: widget.subjectId,
            commandId: _pendingRefresh,
          );
          if (!mounted) return;
          _refreshed = true;
        }
      }
      final (step, texts) = await repo.step(
        context: 'teacher_settings',
        contextRef: widget.subjectId,
      );
      if (!mounted) return;
      _step = step;
      _texts = texts;
    } on ConnectSurfaceDark {
      if (mounted) _hidden = true;
    } on ConnectRefusal catch (error) {
      if (mounted) {
        _hidden = const {401, 403, 404}.contains(error.status);
        _failed = !_hidden;
      }
    } catch (_) {
      if (mounted) _failed = true;
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final step = _step;
    if (_hidden || (step == null && !_busy && !_failed)) {
      return const SizedBox.shrink();
    }
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (_busy) const LinearProgressIndicator(),
            if (_failed) ...[
              if (_texts.textOrNull('connect.bootstrap.member.load_failed')
                  case final text?)
                Text(text),
              if (_texts.isEmpty)
                IconButton(
                  onPressed: _busy ? null : _read,
                  tooltip: MaterialLocalizations.of(
                    context,
                  ).refreshIndicatorSemanticLabel,
                  icon: const Icon(Icons.refresh),
                ),
              if (_texts.textOrNull('connect.bootstrap.member.retry')
                  case final label?)
                TextButton(onPressed: _busy ? null : _read, child: Text(label)),
            ],
            if (step != null)
              ConnectAccountStepWidget(
                step: step,
                texts: _texts,
                context: 'teacher_settings',
                contextRef: widget.subjectId,
              ),
          ],
        ),
      ),
    );
  }
}
