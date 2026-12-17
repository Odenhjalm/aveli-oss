import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/practice/application/staff_practice_report_provider.dart';
import 'package:aveli/features/practice/data/staff_practice_report.dart';
import 'package:aveli/features/practice/presentation/practice_read_state.dart';
import 'package:aveli/features/practice/presentation/practice_report_read_view.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';

class StaffPracticeReportPage extends StatelessWidget {
  const StaffPracticeReportPage({super.key, required this.target});
  final StaffPracticeReportTarget? target;
  @override
  Widget build(BuildContext context) => AppScaffold(
    title: '',
    neutralBackground: true,
    showHomeAction: false,
    useBasePage: false,
    body: SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: StaffPracticeReportReader(target: target),
    ),
  );
}

class StaffPracticeReportReader extends ConsumerStatefulWidget {
  const StaffPracticeReportReader({super.key, required this.target});
  final StaffPracticeReportTarget? target;
  @override
  ConsumerState<StaffPracticeReportReader> createState() =>
      _StaffPracticeReportReaderState();
}

class _StaffPracticeReportReaderState
    extends ConsumerState<StaffPracticeReportReader>
    with WidgetsBindingObserver {
  StaffPracticeReport? _data;
  SurfaceTextBundle? _text;
  Object? _error;
  bool _loading = true, _foreground = true;
  late bool _posture;
  String? _session;
  int _epoch = 0;
  CancelToken? _cancel;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _session = ref.read(authSessionScopeProvider).cacheKey;
    _posture = ref.read(staffPracticeReadPostureProvider);
    unawaited(_load());
  }

  @override
  void didUpdateWidget(covariant StaffPracticeReportReader oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.target != widget.target) _reset();
  }

  void _reset() {
    _epoch++;
    _cancel?.cancel();
    _cancel = null;
    _data = null;
    _error = null;
    _loading = false;
    unawaited(_load());
  }

  bool _current(
    int epoch,
    StaffPracticeReportTarget? target,
    String? session,
  ) =>
      mounted &&
      _foreground &&
      epoch == _epoch &&
      target == widget.target &&
      session == _session;
  Future<void> _load() async {
    if (!_foreground) return;
    final epoch = ++_epoch, target = widget.target, session = _session;
    _cancel?.cancel();
    final cancel = _cancel = CancelToken();
    setState(() {
      _data = null;
      _error = null;
      _loading = true;
    });
    try {
      final repository = ref.read(staffPracticeReportRepositoryProvider);
      final text = _text ?? await repository.bootstrap(cancelToken: cancel);
      if (!_current(epoch, target, session)) return;
      setState(() {
        _text = text;
      });
      if (!_posture || session == null || target == null) {
        setState(() {
          _loading = false;
        });
        return;
      }
      final data = await repository.read(target, cancelToken: cancel);
      if (!_current(epoch, target, session) || !_posture) return;
      setState(() {
        _data = data;
        _loading = false;
      });
    } catch (e) {
      if (!_current(epoch, target, session)) return;
      setState(() {
        _data = null;
        _error = e;
        _loading = false;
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
    _data = null;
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
    ref.listen(staffPracticeReadPostureProvider, (_, next) {
      if (next != _posture) {
        setState(() {
          _posture = next;
          _reset();
        });
      }
    });
    if (!_posture || _session == null || !_foreground || widget.target == null) {
      return PracticeReadState(
        surface: 'operator',
        loading: _loading,
        denied: !_loading,
        text: _text,
        onRetry: () => unawaited(_load()),
      );
    }
    if (_data == null) {
      return PracticeReadState(
        surface: 'operator',
        loading: _loading,
        error: _error,
        text: _text,
        onRetry: () => unawaited(_load()),
      );
    }
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Align(
              alignment: Alignment.centerRight,
              child: IconButton(
                key: const ValueKey('staff-report-refresh'),
                tooltip: _text?.textOrNull('practice.bootstrap.operator.retry'),
                onPressed: () => unawaited(_load()),
                icon: const Icon(Icons.refresh),
              ),
            ),
            PracticeReportReadView(content: _data!.content),
          ],
        ),
      ),
    );
  }
}
