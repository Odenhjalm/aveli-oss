import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/practice/application/staff_practice_report_provider.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';
import 'package:aveli/features/practice/presentation/practice_read_state.dart';
import 'package:aveli/features/practice/presentation/practice_report_read_view.dart';
import 'package:aveli/features/studio/application/studio_practice_provider.dart';
import 'package:aveli/features/studio/data/studio_practice.dart';

class StudioPracticePanel extends ConsumerStatefulWidget {
  const StudioPracticePanel({
    super.key,
    required this.familyId,
    required this.bootstrapText,
  });
  final String familyId;
  final SurfaceTextBundle bootstrapText;
  @override
  ConsumerState<StudioPracticePanel> createState() =>
      _StudioPracticePanelState();
}

class _StudioPracticePanelState extends ConsumerState<StudioPracticePanel>
    with WidgetsBindingObserver {
  StudioPracticeRead? _page;
  final _items = <StudioPracticeItem>[];
  StudioPracticeReport? _report;
  Object? _error, _reportError;
  String? _approving, _approvalNotice, _approvalError, _approvalFor;
  final _approvalIds = <(String, String, String), String>{};
  bool _confirming = false;
  int _approvalEpoch = 0;
  bool _loading = true, _reading = false, _foreground = true;
  String? _session, _selected;
  int _epoch = 0, _reportEpoch = 0;
  CancelToken? _cancel, _reportCancel;
  late bool _posture;
  SurfaceTextBundle get _text => _page?.text ?? widget.bootstrapText;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _session = ref.read(authSessionScopeProvider).cacheKey;
    _posture = ref.read(studioPracticeReadPostureProvider);
    unawaited(_load());
  }

  @override
  void didUpdateWidget(covariant StudioPracticePanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.familyId != widget.familyId) _reset();
  }

  void _clearReport() {
    _reportEpoch++;
    _reportCancel?.cancel();
    _reportCancel = null;
    _report = null;
    _reportError = null;
    _selected = null;
    _reading = false;
  }

  void _reset() {
    _epoch++;
    _cancel?.cancel();
    _cancel = null;
    _page = null;
    _items.clear();
    _error = null;
    _loading = false;
    _approvalEpoch++;
    _confirming = false;
    _approving = _approvalNotice = _approvalError = _approvalFor = null;
    _clearReport();
    unawaited(_load());
  }

  bool _current(int epoch, String family, String? session) =>
      mounted &&
      _foreground &&
      _posture &&
      _session != null &&
      epoch == _epoch &&
      family == widget.familyId &&
      session == _session;
  Future<void> _load({bool more = false}) async {
    if (!_foreground || !_posture || _session == null) {
      _loading = false;
      return;
    }
    final cursor = more ? _page?.cursor : null;
    if (more && cursor == null) return;
    final epoch = ++_epoch, family = widget.familyId, session = _session;
    _cancel?.cancel();
    final cancel = _cancel = CancelToken();
    setState(() {
      _loading = true;
      _error = null;
      if (!more) {
        _clearReport();
        _page = null;
        _items.clear();
      }
    });
    try {
      final result = await ref
          .read(studioPracticeRepositoryProvider)
          .read(family, cursor: cursor, cancelToken: cancel);
      if (!_current(epoch, family, session)) return;
      final ids = _items.map((e) => e.booking).toSet();
      if (result.items.any((e) => !ids.add(e.booking))) {
        throw const PracticeReadFailure(technical: true);
      }
      setState(() {
        _page = result;
        _items.addAll(result.items);
        _loading = false;
      });
    } catch (e) {
      if (!_current(epoch, family, session)) return;
      setState(() {
        _page = null;
        _items.clear();
        _error = e;
        _loading = false;
      });
    }
  }

  bool _approvalCurrent(int epoch, String family, String? session) =>
      mounted &&
      _foreground &&
      _posture &&
      session != null &&
      epoch == _approvalEpoch &&
      family == widget.familyId &&
      session == _session;

  Future<void> _approve(
    StudioPracticeItem item,
    StudioPracticeApproval approval,
  ) async {
    if (_confirming ||
        _approving != null ||
        !_foreground ||
        !_posture ||
        _session == null) {
      return;
    }
    final family = widget.familyId, session = _session!;
    final epoch = ++_approvalEpoch;
    setState(() => _confirming = true);
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(approval.label),
        content: Text(approval.confirm),
        actions: [
          TextButton(
            key: const ValueKey('practice-approve-cancel'),
            onPressed: () => Navigator.of(context).pop(false),
            child: Text(MaterialLocalizations.of(context).cancelButtonLabel),
          ),
          FilledButton(
            key: const ValueKey('practice-approve-confirm'),
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(approval.label),
          ),
        ],
      ),
    );
    if (!_approvalCurrent(epoch, family, session)) return;
    setState(() => _confirming = false);
    if (confirmed != true) return;
    final id = _approvalIds.putIfAbsent((
      session,
      family,
      item.round,
    ), () => const Uuid().v4());
    setState(() {
      _approving = item.round;
      _approvalFor = item.round;
      _approvalError = null;
      _approvalNotice = null;
    });
    try {
      final notice = await ref
          .read(studioPracticeRepositoryProvider)
          .approve(family, item, id);
      if (!_approvalCurrent(epoch, family, session)) return;
      setState(() {
        _approving = null;
        _approvalNotice = notice;
      });
      await _load();
    } catch (error) {
      if (!_approvalCurrent(epoch, family, session)) return;
      setState(() {
        _approving = null;
        _approvalError = error is PracticeReadFailure && error.message != null
            ? error.message
            : _text.text('practice.bootstrap.studio.load_failed');
      });
    }
  }

  bool _readCurrent(int reportEpoch, String family, String? session) =>
      mounted &&
      _foreground &&
      _posture &&
      _session != null &&
      reportEpoch == _reportEpoch &&
      family == widget.familyId &&
      session == _session;

  Future<void> _read(StudioPracticeItem item) async {
    if (!_posture || _session == null || !_foreground) return;
    final family = widget.familyId, session = _session;
    _clearReport();
    final reportEpoch = _reportEpoch;
    final cancel = _reportCancel = CancelToken();
    setState(() {
      _selected = item.booking;
      _reading = true;
    });
    try {
      final value = await ref
          .read(studioPracticeRepositoryProvider)
          .report(family, item, cancelToken: cancel);
      if (!_readCurrent(reportEpoch, family, session)) {
        return;
      }
      setState(() {
        _report = value;
        _reading = false;
      });
    } catch (e) {
      if (!_readCurrent(reportEpoch, family, session)) {
        return;
      }
      setState(() {
        _report = null;
        _reportError = e;
        _reading = false;
      });
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final foreground =
        state == AppLifecycleState.resumed ||
        state == AppLifecycleState.inactive;
    if (foreground == _foreground || !mounted) {
      return;
    }
    _foreground = foreground;
    setState(_reset);
    if (!_foreground) {
      WidgetsBinding.instance.scheduleForcedFrame();
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _epoch++;
    _cancel?.cancel();
    _clearReport();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(authSessionScopeProvider.select((s) => s.cacheKey), (_, next) {
      if (next != _session) {
        setState(() {
          _session = next;
          _reset();
        });
      }
    });
    ref.listen(studioPracticeReadPostureProvider, (_, next) {
      if (next != _posture) {
        setState(() {
          _posture = next;
          _reset();
        });
      }
    });
    if (!_posture || _session == null || !_foreground) {
      return PracticeReadState(
        surface: 'studio',
        loading: false,
        denied: true,
        text: widget.bootstrapText,
        onRetry: () {},
      );
    }
    if (_page == null) {
      return PracticeReadState(
        surface: 'studio',
        loading: _loading,
        error: _error,
        text: _text,
        onRetry: () => unawaited(_load()),
      );
    }
    final page = _page!;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Expanded(
                  child: Text(
                    page.presentation.text('title'),
                    style: Theme.of(context).textTheme.headlineSmall,
                  ),
                ),
                IconButton(
                  key: const ValueKey('practice-overview-refresh'),
                  onPressed: _loading ? null : () => unawaited(_load()),
                  tooltip: _text.text('practice.bootstrap.studio.retry'),
                  icon: const Icon(Icons.refresh),
                ),
              ],
            ),
            Text(page.presentation.text('body')),
            if (_approvalNotice case final notice?)
              Padding(
                padding: const EdgeInsets.only(top: 12),
                child: Text(
                  notice,
                  key: const ValueKey('practice-approve-notice'),
                ),
              ),
            for (final item in _items)
              Card(
                margin: const EdgeInsets.only(top: 16),
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        item.student,
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                      const SizedBox(height: 6),
                      Text(item.schedule),
                      Text(
                        '${_text.text('practice.reflection.recipient')}: ${item.recipient}',
                      ),
                      const SizedBox(height: 12),
                      Text(item.status),
                      for (final progress in item.progressTexts)
                        Padding(
                          padding: const EdgeInsets.only(top: 6),
                          child: Text(progress),
                        ),
                      for (final relation in item.relationships)
                        Padding(
                          padding: const EdgeInsets.only(top: 6),
                          child: Text(relation),
                        ),
                      if (item.outcome case final outcome?) ...[
                        const SizedBox(height: 12),
                        Text(
                          outcome.label,
                          key: ValueKey('practice-outcome-${item.booking}'),
                          style: Theme.of(context).textTheme.titleSmall
                              ?.copyWith(
                                color: outcome.failed
                                    ? Theme.of(context).colorScheme.error
                                    : null,
                              ),
                        ),
                        for (final reason in outcome.reasons)
                          Padding(
                            padding: const EdgeInsets.only(top: 4),
                            child: Text(reason),
                          ),
                        if (outcome.counting case final counting?)
                          Padding(
                            padding: const EdgeInsets.only(top: 4),
                            child: Text(counting),
                          ),
                      ],
                      if (item.approval case final approval?) ...[
                        const SizedBox(height: 12),
                        FilledButton(
                          key: ValueKey('practice-approve-${item.round}'),
                          onPressed:
                              _loading || _confirming || _approving != null
                              ? null
                              : () => unawaited(_approve(item, approval)),
                          child: Text(approval.label),
                        ),
                      ],
                      if (_approvalError != null && _approving == null)
                        if (_approvalFor == item.round)
                          Padding(
                            padding: const EdgeInsets.only(top: 6),
                            child: Text(
                              _approvalError!,
                              key: const ValueKey('practice-approve-error'),
                              style: TextStyle(
                                color: Theme.of(context).colorScheme.error,
                              ),
                            ),
                          ),
                      for (final action in item.actions)
                        TextButton(
                          key: ValueKey('practice-open-${item.booking}'),
                          onPressed: _loading
                              ? null
                              : () => unawaited(_read(item)),
                          child: Text(action.label),
                        ),
                      if (_selected == item.booking) ...[
                        const Divider(),
                        if (_report case final report?)
                          PracticeReportReadView(content: report.content)
                        else
                          PracticeReadState(
                            surface: 'studio',
                            loading: _reading,
                            error: _reportError,
                            text: _text,
                            onRetry: () => unawaited(_read(item)),
                          ),
                      ],
                    ],
                  ),
                ),
              ),
            if (_loading)
              const Padding(
                padding: EdgeInsets.all(12),
                child: CircularProgressIndicator(),
              ),
            if (page.more case final label?)
              TextButton(
                onPressed: _loading ? null : () => unawaited(_load(more: true)),
                child: Text(label),
              ),
          ],
        ),
      ),
    );
  }
}
