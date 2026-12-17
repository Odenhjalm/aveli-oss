import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/admin/presentation/admin_shell.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'failed_sessions_section.dart';
import 'quality_models.dart';
import 'quality_repository.dart';

class PracticeQualityPage extends ConsumerWidget {
  const PracticeQualityPage({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) =>
      _forSession(ref, navigation: false);
}

class PracticeQualityNavigation extends ConsumerWidget {
  const PracticeQualityNavigation({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) =>
      _forSession(ref, navigation: true);
}

Widget _forSession(WidgetRef ref, {required bool navigation}) {
  final scope = ref.watch(authSessionScopeProvider);
  if (scope.userId?.trim().isNotEmpty != true || scope.cacheKey == null) {
    return const SizedBox.shrink();
  }
  return _QualitySurface(
    key: ValueKey(scope.cacheKey),
    scope: scope.cacheKey!,
    navigation: navigation,
  );
}

class _QualitySurface extends ConsumerStatefulWidget {
  const _QualitySurface({
    super.key,
    required this.scope,
    required this.navigation,
  });
  final String scope;
  final bool navigation;
  @override
  ConsumerState<_QualitySurface> createState() => _QualitySurfaceState();
}

class _QualitySurfaceState extends ConsumerState<_QualitySurface>
    with WidgetsBindingObserver {
  int _epoch = 0;
  bool _foreground = true, _routeCurrent = false, _busy = false, _dark = false;
  CancelToken? _cancel;
  SurfaceTextBundle? _bootstrap;
  String? _navigationTitle, _failure;
  QualityPageResult? _page;
  QualityEntry? _detail;
  List<String?> _trail = const [];

  @override
  void initState() {
    super.initState();
    final state = WidgetsBinding.instance.lifecycleState;
    _foreground = state == null || state == AppLifecycleState.resumed;
    WidgetsBinding.instance.addObserver(this);
  }

  bool _live(int epoch) =>
      mounted &&
      _foreground &&
      _routeCurrent &&
      ModalRoute.of(context)?.isCurrent != false &&
      epoch == _epoch &&
      ref.read(authSessionScopeProvider).cacheKey == widget.scope;

  void _clear() {
    _epoch++;
    _cancel?.cancel();
    _cancel = null;
    _page = null;
    _detail = null;
    _navigationTitle = null;
    _failure = null;
    _trail = const [];
    _busy = _dark = false;
  }

  void _whenVisible() {
    final epoch = _epoch;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_live(epoch)) unawaited(_load());
    });
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final current = ModalRoute.isCurrentOf(context) ?? true;
    if (current != _routeCurrent) {
      _routeCurrent = current;
      _clear();
      if (current && _foreground) _whenVisible();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final visible = state == AppLifecycleState.resumed;
    if (visible == _foreground || !mounted) return;
    setState(() {
      _foreground = visible;
      _clear();
    });
    if (visible && _routeCurrent) _whenVisible();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _clear();
    super.dispose();
  }

  Future<void> _load({
    List<String?> trail = const [null],
    String? detail,
    bool open = false,
  }) async {
    if (!_live(_epoch)) return;
    setState(() {
      _clear();
      _busy = true;
    });
    final epoch = _epoch;
    final token = _cancel = CancelToken();
    final repo = ref.read(practiceQualityRepositoryProvider);
    try {
      if (!widget.navigation && _bootstrap == null) {
        try {
          final bootstrap = await repo.bootstrap(token);
          if (!_live(epoch)) return;
          setState(() => _bootstrap = bootstrap);
        } catch (_) {
          if (!_live(epoch)) return;
        }
      }
      if (detail != null) {
        final entry = await repo.detail(detail, token);
        if (!_live(epoch)) return;
        setState(() {
          _detail = entry;
          _trail = trail;
          _busy = false;
        });
      } else {
        final list = await repo.list(token, cursor: trail.last);
        if (!_live(epoch)) return;
        if (list.next != null && trail.contains(list.next)) {
          throw const QualityFailure(technical: true);
        }
        setState(() {
          if (widget.navigation) {
            _navigationTitle = list.title;
          } else {
            _page = list;
            _trail = trail;
          }
          _busy = false;
        });
        if (open && mounted && _live(epoch)) {
          context.goNamed(AppRoute.adminPracticeQuality);
        }
      }
    } catch (error) {
      if (!_live(epoch)) return;
      final failure = error is QualityFailure
          ? error
          : const QualityFailure(technical: true);
      setState(() {
        _clear();
        _dark = failure.dark;
        _failure =
            failure.message ??
            _bootstrap?.textOrNull(
              (failure.technical ? QualityText.technical : QualityText.failed)
                  .id,
            );
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!_routeCurrent || !_foreground || _dark) return const SizedBox.shrink();
    if (widget.navigation) {
      final title = _navigationTitle;
      return title == null
          ? const SizedBox.shrink()
          : TextButton.icon(
              key: const ValueKey('admin-nav-practice-quality'),
              onPressed: () => _load(open: true),
              icon: const Icon(Icons.fact_check_outlined),
              label: Text(title),
            );
    }
    final page = _page, entry = _detail;
    if (page == null && entry == null) {
      final loading = _bootstrap?.textOrNull(QualityText.loading.id);
      final retry = _bootstrap?.textOrNull(QualityText.retry.id);
      return Scaffold(
        body: Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (_busy) ...[
                const CircularProgressIndicator(),
                if (loading != null) Text(loading),
              ] else ...[
                if (_failure != null) Text(_failure!),
                if (retry == null)
                  IconButton(icon: const Icon(Icons.refresh), onPressed: _load)
                else
                  TextButton(onPressed: _load, child: Text(retry)),
              ],
            ],
          ),
        ),
      );
    }
    return AdminShell(
      activeDestination: AdminShellDestination.practiceQuality,
      title: entry?.title ?? page!.title,
      subtitle: entry?.body ?? page!.body,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (entry != null || _trail.length > 1)
            BackButton(
              onPressed: () => _load(
                trail: entry != null
                    ? _trail
                    : _trail.sublist(0, _trail.length - 1),
              ),
            ),
          if (entry != null) ...[
            _reference(Icons.workspace_premium_outlined, entry.credential),
            for (final schedule in entry.schedules) Text(schedule),
            for (final label in entry.relationships) Text(label),
            for (final ref in entry.bookings)
              _reference(Icons.event_outlined, ref),
            for (final ref in entry.actors)
              _reference(Icons.person_outline, ref),
            for (final ref in entry.corrections) _reference(Icons.history, ref),
          ] else ...[
            for (final item in page!.items)
              ListTile(
                key: ValueKey('quality-row-${item.ref}'),
                leading: Icon(
                  item.warning
                      ? Icons.warning_amber_rounded
                      : Icons.fact_check_outlined,
                ),
                title: Text(item.credential),
                subtitle: Text(
                  [
                    ...item.schedules,
                    ...item.relationships,
                    item.body,
                  ].join('\n'),
                ),
                onTap: () => _load(trail: _trail, detail: item.ref),
              ),
            if (page.next != null)
              TextButton(
                onPressed: () => _load(trail: [..._trail, page.next]),
                child: Text(page.more!),
              ),
            const PracticeFailedSessionsSection(),
          ],
        ],
      ),
    );
  }

  Widget _reference(IconData icon, String value) => Row(
    children: [
      Icon(icon),
      const SizedBox(width: 8),
      Flexible(child: SelectableText(value)),
    ],
  );
}
