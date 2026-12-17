library;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/classrooms/data/live_lesson_closure_window.dart';
import 'package:aveli/features/classrooms/data/live_lesson_closure_window_repository.dart';


const Key closureWindowKey = Key('live-lesson-closure-window');
const Key closureWindowListKey = Key('live-lesson-closure-window-list');
const Key closureWindowSaveKey = Key('live-lesson-closure-window-save');
const Key closureWindowDismissKey = Key('live-lesson-closure-window-dismiss');
const Key closureWindowRemovedKey = Key('live-lesson-closure-window-removed');
const Key closureWindowExpiredKey = Key('live-lesson-closure-window-expired');
const Key closureWindowSummaryKey = Key('live-lesson-closure-window-summary');

Key closureWindowItemKey(String messageId) =>
    Key('live-lesson-closure-window-item-$messageId');

enum _Phase { loading, choosing, saving, saved, alreadyRemoved, expired, failed }

class LiveLessonClosureWindow extends ConsumerStatefulWidget {
  const LiveLessonClosureWindow({
    super.key,
    required this.gatheringId,
    this.initialWindow,
    this.onFinished,
  });

  final String gatheringId;

  final ClosureWindow? initialWindow;

  final VoidCallback? onFinished;

  @override
  ConsumerState<LiveLessonClosureWindow> createState() =>
      _LiveLessonClosureWindowState();
}

class _LiveLessonClosureWindowState
    extends ConsumerState<LiveLessonClosureWindow> {
  _Phase _phase = _Phase.loading;
  ClosureWindow? _window;
  final Set<String> _selected = <String>{};
  int _savedCount = 0;

  @override
  void initState() {
    super.initState();
    final initial = widget.initialWindow;
    if (initial != null) {
      _window = initial;
      _phase = _phaseFor(initial);
      return;
    }
    _load();
  }

  static _Phase _phaseFor(ClosureWindow window) => switch (window.state) {
    ClosureWindowState.offered => _Phase.choosing,
    ClosureWindowState.alreadyRemoved => _Phase.alreadyRemoved,
    ClosureWindowState.noConversation => _Phase.saved,
    ClosureWindowState.notOffered => _Phase.saved,
  };

  Future<void> _load() async {
    try {
      final window = await ref
          .read(liveLessonClosureWindowRepositoryProvider)
          .readWindow(gatheringId: widget.gatheringId);
      if (!mounted) return;
      setState(() {
        _window = window;
        _phase = _phaseFor(window);
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _phase = _Phase.failed);
    }
  }

  Future<void> _save() async {
    setState(() => _phase = _Phase.saving);
    try {
      final fresh = await ref
          .read(liveLessonClosureWindowRepositoryProvider)
          .readWindow(gatheringId: widget.gatheringId);
      if (!mounted) return;
      if (!fresh.isOffered) {
        setState(() {
          _window = fresh;
          _phase = _Phase.expired;
        });
        return;
      }

      final result = await ref
          .read(liveLessonClosureWindowRepositoryProvider)
          .save(
            gatheringId: widget.gatheringId,
            savedMessageIds: _selected.toList(growable: false),
          );
      if (!mounted) return;
      setState(() {
        _savedCount = result.savedCount;
        _phase = result.contentsRemoved ? _Phase.saved : _Phase.expired;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _phase = _Phase.failed);
    }
  }

  String _savedSummaryTextId() {
    if (_savedCount == 0) return ClosureWindowTextIds.savedNone;
    if (_savedCount == 1) return ClosureWindowTextIds.savedOne;
    return ClosureWindowTextIds.savedMany;
  }

  void _finish() {
    widget.onFinished?.call();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return AlertDialog(
      key: closureWindowKey,
      title: Text(_title()),
      content: SizedBox(
        width: 520,
        child: _content(theme),
      ),
      actions: _actions(),
    );
  }

  String _text(String textId) => _window?.text.textOrNull(textId) ?? '';

  String _title() => switch (_phase) {
    _Phase.alreadyRemoved ||
    _Phase.expired => _text(ClosureWindowTextIds.removedTitle),
    _ => _text(ClosureWindowTextIds.title),
  };

  Widget _content(ThemeData theme) {
    switch (_phase) {
      case _Phase.loading:
        return const Padding(
          padding: EdgeInsets.symmetric(vertical: 24),
          child: Center(child: CircularProgressIndicator()),
        );
      case _Phase.failed:
        return Text(_text(ClosureWindowTextIds.failed));
      case _Phase.alreadyRemoved:
        return Text(
          _text(ClosureWindowTextIds.removedBody),
          key: closureWindowRemovedKey,
        );
      case _Phase.expired:
        return Text(
          _text(ClosureWindowTextIds.expiredBody),
          key: closureWindowExpiredKey,
        );
      case _Phase.saved:
        return Text(
          _text(_savedSummaryTextId()),
          key: closureWindowSummaryKey,
        );
      case _Phase.choosing:
      case _Phase.saving:
        return _chooser(theme);
    }
  }

  Widget _chooser(ThemeData theme) {
    final window = _window;
    final items = window?.items ?? const <ClosureWindowItem>[];
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          _text(ClosureWindowTextIds.intro),
          style: theme.textTheme.bodyMedium,
        ),
        const SizedBox(height: 16),
        if (items.isEmpty)
          Text(_text(ClosureWindowTextIds.empty))
        else
          Flexible(
            child: ListView.builder(
              key: closureWindowListKey,
              shrinkWrap: true,
              itemCount: items.length,
              itemBuilder: (context, index) => _row(items[index], theme),
            ),
          ),
      ],
    );
  }

  Widget _row(ClosureWindowItem item, ThemeData theme) {
    final body = item.messageBody ?? '';
    final author = item.authorDisplayName;
    final subtitle = author == null || author.isEmpty ? null : Text(author);

    if (!item.promotable) {
      return ListTile(
        key: closureWindowItemKey(item.messageId),
        enabled: false,
        leading: const Icon(Icons.block_outlined),
        title: Text(body),
        subtitle: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            if (subtitle != null) subtitle,
            Text(
              _text(ClosureWindowTextIds.notPromotable),
              style: theme.textTheme.bodySmall,
            ),
          ],
        ),
      );
    }

    final selected = _selected.contains(item.messageId);
    return CheckboxListTile(
      key: closureWindowItemKey(item.messageId),
      value: selected,
      onChanged: _phase == _Phase.saving
          ? null
          : (value) {
              setState(() {
                if (value == true) {
                  _selected.add(item.messageId);
                } else {
                  _selected.remove(item.messageId);
                }
              });
            },
      title: Text(body),
      subtitle: subtitle,
    );
  }

  List<Widget> _actions() {
    switch (_phase) {
      case _Phase.loading:
        return const <Widget>[];
      case _Phase.saved:
      case _Phase.alreadyRemoved:
      case _Phase.expired:
      case _Phase.failed:
        return <Widget>[
          TextButton(
            key: closureWindowDismissKey,
            onPressed: _finish,
            child: Text(_text(ClosureWindowTextIds.dismiss)),
          ),
        ];
      case _Phase.choosing:
      case _Phase.saving:
        final saving = _phase == _Phase.saving;
        return <Widget>[
          TextButton(
            key: closureWindowDismissKey,
            onPressed: saving ? null : _finish,
            child: Text(_text(ClosureWindowTextIds.dismiss)),
          ),
          FilledButton(
            key: closureWindowSaveKey,
            onPressed: saving || _selected.isEmpty ? null : _save,
            child: Text(_text(ClosureWindowTextIds.save)),
          ),
        ];
    }
  }
}

class LiveLessonClosureWindowMount extends ConsumerStatefulWidget {
  const LiveLessonClosureWindowMount({
    super.key,
    required this.liveState,
    required this.gatheringId,
  });

  final String liveState;

  final String? gatheringId;

  @override
  ConsumerState<LiveLessonClosureWindowMount> createState() =>
      _LiveLessonClosureWindowMountState();
}

class _LiveLessonClosureWindowMountState
    extends ConsumerState<LiveLessonClosureWindowMount> {
  static const String _endedState = 'ended';

  final Set<String> _opened = <String>{};
  bool _showing = false;

  @override
  void initState() {
    super.initState();
    _maybeOpen();
  }

  @override
  void didUpdateWidget(covariant LiveLessonClosureWindowMount oldWidget) {
    super.didUpdateWidget(oldWidget);
    _maybeOpen();
  }

  Future<void> _maybeOpen() async {
    final gatheringId = widget.gatheringId?.trim();
    if (widget.liveState.trim() != _endedState) return;
    if (gatheringId == null || gatheringId.isEmpty) return;
    if (_showing || _opened.contains(gatheringId)) return;

    _opened.add(gatheringId);
    _showing = true;

    final ClosureWindow? window = await _openWithRetry(gatheringId);
    if (window == null) {
      _showing = false;
      return;
    }

    if (!mounted || !window.isOffered) {
      _showing = false;
      return;
    }

    await showDialog<void>(
      context: context,
      barrierDismissible: true,
      builder: (dialogContext) => LiveLessonClosureWindow(
        gatheringId: gatheringId,
        initialWindow: window,
        onFinished: () => Navigator.of(dialogContext).pop(),
      ),
    );
    if (mounted) _showing = false;
  }

  Future<ClosureWindow?> _openWithRetry(String gatheringId) async {
    const attempts = 3;
    const backoff = Duration(seconds: 2);
    for (var attempt = 1; attempt <= attempts; attempt++) {
      try {
        return await ref
            .read(liveLessonClosureWindowRepositoryProvider)
            .openWindow(gatheringId: gatheringId);
      } catch (_) {
        if (attempt == attempts) return null;
        await Future<void>.delayed(backoff);
        if (!mounted) return null;
      }
    }
    return null;
  }

  @override
  Widget build(BuildContext context) => const SizedBox.shrink();
}
