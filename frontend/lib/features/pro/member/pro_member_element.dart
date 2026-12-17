import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/connect/member/connect_account_step.dart';
import 'pro_member_models.dart';
import 'pro_member_providers.dart';
import 'pro_terms_text.dart';

class ProMemberElement extends ConsumerWidget {
  const ProMemberElement({super.key, required this.courseFamilyId});
  final String courseFamilyId;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!ref.watch(proMemberOnWebProvider)) return const SizedBox.shrink();
    final session = ref.watch(authSessionScopeProvider).cacheKey;
    if (session == null) return const SizedBox.shrink();
    return _Member(
      key: ValueKey((session, courseFamilyId)),
      courseFamilyId: courseFamilyId,
    );
  }
}

class _Member extends ConsumerStatefulWidget {
  const _Member({super.key, required this.courseFamilyId});
  final String courseFamilyId;
  @override
  ConsumerState<_Member> createState() => _MemberState();
}

class _MemberState extends ConsumerState<_Member> with WidgetsBindingObserver {
  ProMemberProjection? _projection;
  ProMemberTerms? _terms;
  SurfaceTextBundle _texts = SurfaceTextBundle.empty;
  bool _busy = false,
      _dark = false,
      _failed = false,
      _accepted = false,
      _ackScheduled = false,
      _ackLost = false;
  String? _pending, _message;
  String? _unarrived;
  String? _connectPending;
  late final String? _sessionKey;
  bool _foreground = true;
  int _generation = 0;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _sessionKey = ref.read(authSessionScopeProvider).cacheKey;
    Future.microtask(_load);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _generation++;
    _projection = null;
    _terms = null;
    _pending = null;
    super.dispose();
  }

  bool _current(int generation) =>
      mounted &&
      _foreground &&
      generation == _generation &&
      ref.read(authSessionScopeProvider).cacheKey == _sessionKey;
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final active =
        state == AppLifecycleState.resumed ||
        state == AppLifecycleState.inactive;
    if (active == _foreground) return;
    _foreground = active;
    _generation++;
    _projection = null;
    _terms = null;
    _accepted = false;
    _busy = false;
    _message = null;
    _failed = false;
    if (mounted) setState(() {});
    if (active) {
      _load();
    } else {
      WidgetsBinding.instance.scheduleForcedFrame();
    }
  }

  String? _text(String name) => _texts.textOrNull('pro.bootstrap.member.$name');
  void _error(Object error) {
    final status = error is DioException
        ? error.response?.statusCode
        : error is ProRefusal
        ? error.status
        : null;
    if (error is ProSurfaceDark || status == 401 || status == 403) {
      _dark = true;
      _projection = null;
      _terms = null;
      _pending = null;
      _connectPending = null;
      _message = null;
      return;
    }
    _failed = true;
    _projection = null;
    _terms = null;
    _message = error is ProRefusal ? error.message : _text('technical_failed');
  }

  Future<void> _load() async {
    if (!_current(_generation) || _busy) return;
    final generation = ++_generation;
    setState(() {
      _busy = true;
      _failed = false;
      _message = null;
      _accepted = false;
      _terms = null;
      _ackScheduled = false;
    });
    try {
      final repo = ref.read(proMemberRepositoryProvider);
      final texts = await repo.bootstrap();
      if (!_current(generation)) return;
      _texts = texts;
      if (_pending != null) {
        try {
          await repo.command(_pending!);
        } on ProRefusal catch (refusal) {
          if (refusal.code != 'pro_command_not_found') rethrow;
          _unarrived = _pending;
        }
        if (!_current(generation)) return;
        _pending = null;
      }
      await _read(generation);
    } catch (error) {
      if (_current(generation)) _error(error);
    } finally {
      if (_current(generation)) setState(() => _busy = false);
    }
  }

  Future<void> _read(int generation) async {
    final projection = await ref
        .read(proMemberRepositoryProvider)
        .projection(widget.courseFamilyId);
    if (!_current(generation)) return;
    _projection = projection;
    _texts = projection.texts;
    _ackLost = false;
  }

  Future<void> _acknowledge() async {
    final p = _projection;
    if (p == null ||
        !p.questionReady ||
        p.question?.acknowledgementRequired != true ||
        _busy ||
        _pending != null) {
      return;
    }
    final generation = ++_generation;
    setState(() => _busy = true);
    try {
      await ref.read(proMemberRepositoryProvider).acknowledge(p.question!);
      if (!_current(generation)) return;
      await _read(generation);
    } catch (error) {
      if (_current(generation)) {
        if (error is ProSurfaceDark || error is ProRefusal) {
          _error(error);
        } else {
          _ackLost = true;
        }
      }
    } finally {
      if (_current(generation)) setState(() => _busy = false);
    }
  }

  Future<void> _act(ProMemberAction action) async {
    if (_busy ||
        _pending != null ||
        !action.ready ||
        _projection?.offerReady != true) {
      return;
    }
    final generation = ++_generation;
    final commandId = action.kind == 'view_application_terms'
        ? null
        : _unarrived ?? const Uuid().v4();
    if (commandId != null) _unarrived = null;
    _pending = commandId;
    setState(() {
      _busy = true;
      _failed = false;
      _message = null;
    });
    try {
      final repo = ref.read(proMemberRepositoryProvider);
      if (action.kind == 'view_application_terms') {
        final terms = await repo.terms();
        if (!_current(generation)) return;
        final submit = _projection!.actions.where(
          (a) => a.kind == 'submit_application',
        );
        if (submit.length != 1 || !terms.binds(submit.single)) {
          throw StateError('Terms changed');
        }
        _terms = terms;
        _accepted = false;
      } else {
        if (action.kind == 'submit_application') {
          if (!_accepted || _terms == null || !_terms!.binds(action)) {
            throw StateError('Terms acceptance changed');
          }
          await repo.submit(action, _terms!, commandId: commandId);
        } else {
          await repo.answer(
            action,
            presentationRef: _projection?.question?.presentationRef,
            commandId: commandId,
          );
        }
        if (!_current(generation)) return;
        _pending = null;
        _accepted = false;
        _terms = null;
        await _read(generation);
      }
    } on ProUnknownOutcome catch (error) {
      if (_current(generation)) {
        _pending = error.commandId;
        _failed = true;
        _message = _text('technical_failed');
      }
    } catch (error) {
      if (_current(generation)) {
        _pending = null;
        _accepted = false;
        _terms = null;
        _error(error);
      }
    } finally {
      if (_current(generation)) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_dark || !_foreground) return const SizedBox.shrink();
    final p = _projection;
    if (p != null &&
        p.questionReady &&
        p.question!.acknowledgementRequired &&
        !_ackScheduled &&
        !_busy &&
        _pending == null) {
      _ackScheduled = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _acknowledge();
      });
    }
    final incomplete =
        p != null &&
        (!p.presentation.ready ||
            !p.offerReady ||
            (p.question != null && !p.questionReady) ||
            p.actions.any((a) => !a.ready) ||
            p.notices.any((n) => !n.ready));
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (p?.question != null && p!.questionReady) ...[
            Text(p.question!.question.body),
            for (final info in p.question!.info) Text(info.body),
          ] else if (p?.question == null && p?.presentation.ready == true) ...[
            if (p!.presentation.title != null)
              Text(
                p.presentation.title!,
                style: Theme.of(context).textTheme.titleMedium,
              ),
            Text(p.presentation.body),
          ],
          if (p != null) ...[
            for (final notice in p.notices)
              if (notice.ready) Text(notice.body),
            for (final right in p.rights)
              if (right.presentation.ready) ...[
                Text(right.familyTitle),
                Text(right.presentation.body),
              ],
            if (p.offerReady)
              for (final info in p.changeInfo ?? <ProMemberText>[])
                Text(info.body),
            if (_terms != null) ProTermsText(_terms!.body),
            for (final action in p.actions)
              if (action.ready &&
                  p.offerReady &&
                  (p.question == null || p.questionReady)) ...[
                if (action.consequence != null) Text(action.consequence!),
                if (action.kind == 'submit_application' &&
                    action.acceptanceLabel != null)
                  CheckboxListTile(
                    value: _accepted,
                    onChanged:
                        _busy ||
                            _pending != null ||
                            _terms?.binds(action) != true
                        ? null
                        : (value) => setState(() => _accepted = value == true),
                    title: Text(action.acceptanceLabel!),
                    controlAffinity: ListTileControlAffinity.leading,
                  ),
                TextButton(
                  onPressed:
                      _busy ||
                          _pending != null ||
                          (p.question?.acknowledgementRequired == true &&
                              !_ackLost) ||
                          (action.kind == 'submit_application' &&
                              (!_accepted || _terms?.binds(action) != true))
                      ? null
                      : () => _act(action),
                  child: Text(action.label),
                ),
              ],
          ],
          if (_message != null) Text(_message!),
          if ((incomplete || _failed) &&
              _message == null &&
              _text('technical_failed') != null)
            Text(_text('technical_failed')!),
          if ((incomplete || _failed) && _text('retry') != null)
            TextButton(
              onPressed: _busy ? null : _load,
              child: Text(_text('retry')!),
            ),
          if (_failed && _text('retry') == null)
            IconButton(
              key: const ValueKey('pro-member-bootstrap-retry'),
              onPressed: _busy ? null : _load,
              icon: const Icon(Icons.refresh),
            ),
          if (_busy && _text('loading') != null) Text(_text('loading')!),
          if (_busy) const LinearProgressIndicator(),
          if (p?.account != null && _pending == null)
            ConnectAccountStepWidget(
              step: p!.account!,
              texts: p.accountTexts,
              context: proDiplomaView,
              contextRef: widget.courseFamilyId,
              pendingCommandId: _connectPending,
              onPendingCommandChanged: (id) => _connectPending = id,
            ),
          if (p?.accountInvalid == true && _text('technical_failed') != null)
            Text(_text('technical_failed')!),
        ],
      ),
    );
  }
}
