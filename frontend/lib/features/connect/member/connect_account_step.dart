import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/release/connect_link_certification.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'connect_account_models.dart';
import 'connect_account_providers.dart';

class ConnectAccountStepWidget extends ConsumerWidget {
  const ConnectAccountStepWidget({
    super.key,
    required this.step,
    required this.texts,
    required this.context,
    required this.contextRef,
    this.onChanged,
    this.pendingCommandId,
    this.onPendingCommandChanged,
  });
  final ConnectAccountStep step;
  final SurfaceTextBundle texts;
  final String context, contextRef;
  final ValueChanged<ConnectAccountStep?>? onChanged;
  final String? pendingCommandId;
  final ValueChanged<String?>? onPendingCommandChanged;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(authSessionScopeProvider).cacheKey;
    if (session == null) return const SizedBox.shrink();
    return _Step(
      key: ValueKey((session, this.context, contextRef)),
      config: this,
    );
  }
}

class _Step extends ConsumerStatefulWidget {
  const _Step({super.key, required this.config});
  final ConnectAccountStepWidget config;
  @override
  ConsumerState<_Step> createState() => _StepState();
}

class _StepState extends ConsumerState<_Step> with WidgetsBindingObserver {
  ConnectAccountStep? _step;
  late SurfaceTextBundle _texts;
  Timer? _poll;
  int _generation = 0;
  bool _busy = false, _dark = false, _failed = false;
  String? _pending, _message;
  String? _unarrived;
  late final String? _sessionKey;
  bool _foreground = true;
  static const _pollInterval = Duration(seconds: 5);
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _sessionKey = ref.read(authSessionScopeProvider).cacheKey;
    _step = widget.config.step;
    _texts = widget.config.texts;
    _pending = widget.config.pendingCommandId;
    if (_pending != null) {
      Future.microtask(_read);
    } else {
      _schedule();
    }
  }

  @override
  void didUpdateWidget(covariant _Step oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_foreground &&
        !identical(oldWidget.config.step, widget.config.step) &&
        !_busy &&
        _pending == null) {
      _generation++;
      _busy = false;
      _setPending(null);
      _failed = false;
      _message = null;
      _step = widget.config.step;
      _texts = widget.config.texts;
      _schedule();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _generation++;
    _poll?.cancel();
    _step = null;
    _pending = null;
    _message = null;
    super.dispose();
  }

  bool _current(int generation) =>
      mounted &&
      _foreground &&
      generation == _generation &&
      ref.read(authSessionScopeProvider).cacheKey == _sessionKey;
  bool get _validTarget =>
      _step?.actions.every(
        (a) =>
            a.kind == 'refresh_status' ||
            (a.target.context == widget.config.context &&
                a.target.contextRef == widget.config.contextRef),
      ) ??
      false;
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final active =
        state == AppLifecycleState.resumed ||
        state == AppLifecycleState.inactive;
    if (active == _foreground) return;
    _foreground = active;
    _generation++;
    _poll?.cancel();
    _step = null;
    _busy = false;
    _message = null;
    if (mounted) setState(() {});
    if (active) {
      _read();
    } else {
      WidgetsBinding.instance.scheduleForcedFrame();
    }
  }

  String? _text(String name) =>
      _texts.textOrNull('connect.bootstrap.member.$name');
  void _setPending(String? value) {
    _pending = value;
    widget.config.onPendingCommandChanged?.call(value);
  }

  void _schedule() {
    _poll?.cancel();
    if (_foreground &&
        _step?.status == 'creating' &&
        !_busy &&
        !_dark &&
        !_failed &&
        _pending == null) {
      _poll = Timer(_pollInterval, _read);
    }
  }

  Future<void> _read() async {
    if (_busy || !_current(_generation)) return;
    final generation = ++_generation;
    setState(() {
      _busy = true;
      _failed = false;
      _message = null;
    });
    try {
      final repo = ref.read(connectAccountRepositoryProvider);
      if (_pending != null) {
        try {
          final command = await repo.command(_pending!);
          if (!_current(generation)) return;
          if (command.commandId != _pending) {
            throw StateError('Wrong Connect command');
          }
          if (command.step != null) _step = command.step!;
          _message = command.presentation.body;
        } on ConnectRefusal catch (refusal) {
          if (refusal.code != 'connect_command_not_found') rethrow;
          if (!_current(generation)) return;
          _unarrived = _pending;
        }
        _setPending(null);
      }
      final (step, texts) = await repo.step(
        context: widget.config.context,
        contextRef: widget.config.contextRef,
      );
      if (!_current(generation)) return;
      _texts = texts;
      if (step == null) {
        _dark = true;
      } else {
        _step = step;
      }
      widget.config.onChanged?.call(step);
    } catch (error) {
      if (_current(generation)) _error(error);
    } finally {
      if (_current(generation)) {
        setState(() => _busy = false);
        _schedule();
      }
    }
  }

  void _error(Object error) {
    if (error is ConnectSurfaceDark) {
      _dark = true;
      _step = null;
      _setPending(null);
      return;
    }
    final status = error is DioException
        ? error.response?.statusCode
        : error is ConnectRefusal
        ? error.status
        : null;
    if (status == 401 || status == 403) {
      _dark = true;
      _step = null;
      _setPending(null);
      _message = null;
      return;
    }
    _failed = true;
    _message = error is ConnectRefusal
        ? error.message
        : _text('technical_failed');
  }

  Future<void> _act(ConnectAction action) async {
    if (!_current(_generation) || _busy || _pending != null || !_validTarget) {
      return;
    }
    if (action.kind == 'open_onboarding' &&
        !ref.read(connectExternalLinkAllowedProvider)) {
      return;
    }
    final generation = ++_generation;
    _poll?.cancel();
    if (const {
      'request_closure',
      'prepare_teacher_account',
    }.contains(action.kind)) {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          content: Text(action.presentation.confirmation!),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, true),
              child: Text(action.presentation.label!),
            ),
          ],
        ),
      );
      if (!_current(generation) || confirmed != true) {
        _schedule();
        return;
      }
    }
    setState(() {
      _busy = true;
      _failed = false;
      _message = null;
    });
    final commandId = _unarrived ?? const Uuid().v4();
    _unarrived = null;
    _setPending(commandId);
    try {
      final repo = ref.read(connectAccountRepositoryProvider);
      final contextName = widget.config.context,
          contextRef = widget.config.contextRef;
      if (action.kind == 'open_onboarding') {
        final issued = await repo.issueOnboardingLink(
          context: contextName,
          contextRef: contextRef,
          commandId: commandId,
        );
        if (!_current(generation)) {
          issued.takeUrl();
          return;
        }
        _setPending(null);
        final url = issued
            .takeUrl(); // one local hand-over; never stored in state/logs
        if (url == null ||
            !await ref.read(connectExternalLinkLauncherProvider)(
              Uri.parse(url),
            )) {
          throw StateError('Link hand-over failed');
        }
        if (_current(generation)) _message = issued.presentation.body;
      } else {
        final step = switch (action.kind) {
          'prepare_teacher_account' => await repo.prepareAccount(
            context: contextName,
            contextRef: contextRef,
            commandId: commandId,
          ),
          'refresh_status' => await repo.refreshStatus(
            context: contextName,
            contextRef: contextRef,
            commandId: commandId,
          ),
          'request_closure' => await repo.requestClosure(
            context: contextName,
            contextRef: contextRef,
            commandId: commandId,
          ),
          'withdraw_closure_request' => await repo.withdrawClosureRequest(
            context: contextName,
            contextRef: contextRef,
            commandId: commandId,
          ),
          _ => throw StateError('Unknown Connect action'),
        };
        if (!_current(generation)) return;
        _setPending(null);
        _step = step;
        widget.config.onChanged?.call(step);
      }
    } on ConnectUnknownOutcome catch (error) {
      if (_current(generation)) {
        _setPending(error.commandId);
        _failed = true;
        _message = _text('technical_failed');
      }
    } catch (error) {
      if (_current(generation)) {
        _setPending(null);
        _error(error);
      }
    } finally {
      if (_current(generation)) {
        setState(() => _busy = false);
        _schedule();
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_dark || !_foreground) return const SizedBox.shrink();
    if (_step == null) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (_busy) const LinearProgressIndicator(),
          if (!_busy && (_message ?? _text('technical_failed')) != null)
            Text((_message ?? _text('technical_failed'))!),
          if (!_busy && _text('retry') != null)
            TextButton(onPressed: _read, child: Text(_text('retry')!)),
        ],
      );
    }
    final step = ref.watch(connectExternalLinkAllowedProvider)
        ? _step!
        : _step!.withoutExternalLink();
    final body = step.webOnly
        ? _texts.textOrNull('connect.status.web_only.body')
        : step.presentation.body;
    final incomplete =
        body == null ||
        step.notices.any((n) => n.pending) ||
        step.actions.any((a) => !a.renderable) ||
        !_validTarget;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (step.presentation.title != null)
          Text(
            step.presentation.title!,
            style: Theme.of(context).textTheme.titleMedium,
          ),
        if (body != null) Text(body),
        if (step.observed != null)
          Text('${step.observed!.label}: ${step.observed!.valueDisplay}'),
        for (final notice in step.notices)
          if (notice.body != null) Text(notice.body!),
        if (_message != null) Text(_message!),
        if ((incomplete || _failed) &&
            _message == null &&
            _text('technical_failed') != null)
          Text(_text('technical_failed')!),
        if ((incomplete || _failed) && _text('retry') != null)
          TextButton(
            onPressed: _busy ? null : _read,
            child: Text(_text('retry')!),
          ),
        for (final action in step.actions)
          if (action.renderable && body != null && _validTarget)
            TextButton(
              onPressed: _busy || _failed || _pending != null
                  ? null
                  : () => _act(action),
              child: Text(action.presentation.label!),
            ),
        if (_busy) const LinearProgressIndicator(),
      ],
    );
  }
}
