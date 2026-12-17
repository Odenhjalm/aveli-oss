import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/practice/student/student_models.dart';
import 'package:aveli/shared/download/authenticated_download_service.dart';
import 'package:aveli/shared/download/authenticated_download_failure.dart';
import 'practice_material_models.dart';
import 'practice_material_repository.dart';

class PracticeMaterialPanel extends ConsumerStatefulWidget {
  const PracticeMaterialPanel({
    super.key,
    required this.definition,
    this.repository,
    this.onRefreshRequirements,
  });
  final PracticeMaterialDefinition definition;
  final PracticeMaterialRepository? repository;
  final VoidCallback? onRefreshRequirements;
  @override
  ConsumerState<PracticeMaterialPanel> createState() =>
      _PracticeMaterialPanelState();
}

class _PracticeMaterialPanelState extends ConsumerState<PracticeMaterialPanel>
    with WidgetsBindingObserver {
  String? _owner;
  int _epoch = 0;
  bool _foreground = true, _loading = true, _opening = false, _blocked = false;
  bool _routeCurrent = true;
  CancelToken? _cancel;
  SurfaceTextBundle? _bootstrap;
  PracticeTemplateRead? _template;
  List<PracticePdfRead> _pdfs = [];
  MaterialReadFailure? _failure;
  PracticeMaterialRepository get _repository =>
      widget.repository ?? ref.read(practiceMaterialRepositoryProvider);
  bool _live(int epoch) =>
      mounted &&
      _foreground &&
      _routeCurrent &&
      epoch == _epoch &&
      _owner != null &&
      ModalRoute.of(context)?.isCurrent != false &&
      _owner == ref.read(authSessionScopeProvider).cacheKey;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _owner = ref.read(authSessionScopeProvider).cacheKey;
    scheduleMicrotask(_load);
  }

  void _clear() {
    ++_epoch;
    _cancel?.cancel();
    _cancel = null;
    _template = null;
    _pdfs = [];
    _failure = null;
    _opening = false;
    _loading = false;
    _blocked = false;
  }

  @override
  void didUpdateWidget(covariant PracticeMaterialPanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.definition.identity != widget.definition.identity ||
        oldWidget.repository != widget.repository) {
      _clear();
      scheduleMicrotask(_load);
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    _clear();
    if (mounted) setState(() {});
    if (_foreground) unawaited(_load());
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final current = ModalRoute.of(context)?.isCurrent != false;
    if (_routeCurrent != current) {
      _routeCurrent = current;
      _clear();
      if (current) scheduleMicrotask(_load);
    }
  }

  Future<void> _load() async {
    if (!mounted) return;
    _clear();
    if (!_foreground || !_routeCurrent || _owner == null) {
      if (mounted) setState(() {});
      return;
    }
    final epoch = _epoch,
        cancel = _cancel = CancelToken(),
        definition = widget.definition;
    setState(() => _loading = true);
    try {
      final repo = _repository;
      final bootstrap = await repo.bootstrap(cancelToken: cancel);
      if (!_live(epoch)) return;
      setState(() => _bootstrap = bootstrap);
      final template = await repo.template(definition, cancelToken: cancel);
      final pdfs = <PracticePdfRead>[];
      for (final ref in definition.pdfRefs) {
        if (!_live(epoch)) return;
        pdfs.add(await repo.pdf(definition, ref, cancelToken: cancel));
      }
      if (_live(epoch)) {
        setState(() {
          _template = template;
          _pdfs = pdfs;
        });
      }
    } catch (error) {
      if (_live(epoch)) {
        setState(() {
          _failure = error is MaterialReadFailure
              ? error
              : MaterialReadFailure(
                  denied: error is AuthenticatedDownloadFailure && error.denied,
                );
          _blocked = _failure!.denied || _failure!.changed;
          _template = null;
          _pdfs = [];
        });
      }
    } finally {
      if (_live(epoch)) setState(() => _loading = false);
    }
  }

  Future<void> _open(int index) async {
    if (_opening || _loading || _blocked || !_foreground || _owner == null) {
      return;
    }
    final epoch = _epoch, definition = widget.definition;
    setState(() => _opening = true);
    try {
      final fresh = await _repository.pdf(
        definition,
        definition.pdfRefs[index],
        cancelToken: _cancel,
      );
      if (!_live(epoch)) return;
      await ref
          .read(authenticatedDownloadServiceProvider)
          .startDownload(fresh.endpoint, isCurrent: () => _live(epoch));
    } catch (error) {
      if (_live(epoch)) {
        setState(() {
          _failure = error is MaterialReadFailure
              ? error
              : MaterialReadFailure(
                  denied: error is AuthenticatedDownloadFailure && error.denied,
                );
          _template = null;
          _pdfs = [];
          _blocked = _failure!.denied || _failure!.changed;
        });
      }
    } finally {
      if (_live(epoch)) setState(() => _opening = false);
    }
  }

  @override
  void dispose() {
    _clear();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  Widget _field(StudentField field) => Padding(
    padding: const EdgeInsets.only(bottom: 6),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [Text(field.label), if (field.help != null) Text(field.help!)],
    ),
  );
  @override
  Widget build(BuildContext context) {
    ref.listen(authSessionScopeProvider.select((s) => s.cacheKey), (
      before,
      after,
    ) {
      if (before != after) {
        _owner = after;
        _clear();
        unawaited(_load());
      }
    });
    if (!_foreground || !_routeCurrent || _owner == null) {
      return const SizedBox.shrink();
    }
    final d = widget.definition, t = _template, failure = _failure;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (!_blocked && t != null) ...[
          Text(
            d.presentation.text('title'),
            style: Theme.of(context).textTheme.titleMedium,
          ),
          Text(d.presentation.text('body')),
          Text(d.method),
        ],
        if (_loading && _bootstrap != null)
          Text(_bootstrap!.text('practice.bootstrap.material.loading')),
        if (failure != null) ...[
          if (failure.message ??
                  _bootstrap?.textOrNull(
                    'practice.bootstrap.material.load_failed',
                  )
              case final String message)
            Text(message),
          if (_bootstrap != null)
            TextButton(
              onPressed: _loading
                  ? null
                  : () {
                      if (failure.changed &&
                          widget.onRefreshRequirements != null) {
                        widget.onRefreshRequirements!();
                      } else {
                        unawaited(_load());
                      }
                    },
              child: Text(
                _bootstrap!.text('practice.bootstrap.material.retry'),
              ),
            ),
        ],
        if (t != null) ...[
          Text(t.presentation.text('title')),
          Text(t.presentation.text('body')),
          if (t.restriction != null) Text(t.restriction!),
          for (final field in t.template.fields) _field(field),
          for (final variant in t.template.variants) ...[
            Text(variant.label),
            for (final field in variant.fields) _field(field),
          ],
        ],
        for (var i = 0; i < _pdfs.length; i++)
          Row(
            children: [
              Expanded(child: Text(d.pdfLabels[i])),
              TextButton(
                key: ValueKey('practice-pdf-${d.pdfRefs[i]}'),
                onPressed: _opening || _loading
                    ? null
                    : () => unawaited(_open(i)),
                child: Text(_pdfs[i].label),
              ),
            ],
          ),
      ],
    );
  }
}
