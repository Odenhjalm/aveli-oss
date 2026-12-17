import 'dart:async';

import 'package:flutter/material.dart';

enum LiveClassroomReloadBlocker { draft, operation, live, recording, unknown }

final class LiveClassroomReloadGuard extends ChangeNotifier {
  final _owners = <Object, Set<LiveClassroomReloadBlocker> Function()>{};
  final _operations = <Object>{};
  int _epoch = 0;
  bool _closed = false;
  bool _notificationQueued = false;
  LiveClassroomReloadTicket? _reload;

  int get epoch => _epoch;
  bool get updating => _reload != null;
  Set<LiveClassroomReloadBlocker> get blockers {
    final result = <LiveClassroomReloadBlocker>{
      if (_closed) LiveClassroomReloadBlocker.unknown,
      if (_operations.isNotEmpty) LiveClassroomReloadBlocker.operation,
    };
    for (final reader in _owners.values) {
      try {
        result.addAll(reader());
      } catch (_) {
        result.add(LiveClassroomReloadBlocker.unknown);
      }
    }
    return result;
  }

  bool get canReload => !_closed && !updating && blockers.isEmpty;

  void register(Object owner, Set<LiveClassroomReloadBlocker> Function() read) {
    if (_closed) return;
    _owners[owner] = read;
    touch();
  }

  void unregister(Object owner) {
    if (_owners.remove(owner) != null) touch();
  }

  void touch() {
    if (_closed) return;
    _epoch++;
    _notifyLater();
  }

  void _notifyLater() {
    if (_closed || _notificationQueued) return;
    _notificationQueued = true;
    scheduleMicrotask(() {
      _notificationQueued = false;
      if (!_closed) notifyListeners();
    });
  }

  LiveClassroomReloadOperation beginOperation() {
    final token = Object();
    _operations.add(token);
    touch();
    return LiveClassroomReloadOperation._(() {
      if (_operations.remove(token)) touch();
    });
  }

  LiveClassroomReloadTicket? beginReload() {
    if (!canReload) return null;
    final ticket = LiveClassroomReloadTicket._(this, _epoch);
    _reload = ticket;
    _notifyLater();
    return ticket;
  }

  bool _accepts(LiveClassroomReloadTicket ticket) =>
      !_closed &&
      identical(_reload, ticket) &&
      ticket.epoch == _epoch &&
      blockers.isEmpty;

  void _finish(LiveClassroomReloadTicket ticket) {
    if (identical(_reload, ticket)) {
      _reload = null;
      _notifyLater();
    }
  }

  @override
  void dispose() {
    _closed = true;
    _epoch++;
    _owners.clear();
    _operations.clear();
    _reload = null;
    super.dispose();
  }
}

final class LiveClassroomReloadTicket {
  LiveClassroomReloadTicket._(this._guard, this.epoch);
  final LiveClassroomReloadGuard _guard;
  final int epoch;
  bool get isCurrent => _guard._accepts(this);
  void finish() => _guard._finish(this);
}

final class LiveClassroomReloadOperation {
  LiveClassroomReloadOperation._(this._release);
  void Function()? _release;
  void finish() {
    final release = _release;
    _release = null;
    release?.call();
  }
}

final class LiveClassroomReloadScope extends InheritedWidget {
  const LiveClassroomReloadScope({
    super.key,
    required this.guard,
    required super.child,
  });
  final LiveClassroomReloadGuard guard;
  static LiveClassroomReloadGuard? maybeOf(BuildContext context) => context
      .dependOnInheritedWidgetOfExactType<LiveClassroomReloadScope>()
      ?.guard;
  @override
  bool updateShouldNotify(LiveClassroomReloadScope oldWidget) =>
      !identical(guard, oldWidget.guard);
}

mixin LiveClassroomReloadGuardOwner<T extends StatefulWidget> on State<T> {
  final Object _reloadOwner = Object();
  LiveClassroomReloadGuard? _reloadGuard;
  final _reloadTextControllers = <TextEditingController>[];
  Set<LiveClassroomReloadBlocker> get reloadBlockers;
  LiveClassroomReloadGuard? get reloadGuard => _reloadGuard;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final guard = LiveClassroomReloadScope.maybeOf(context);
    if (!identical(guard, _reloadGuard)) {
      _reloadGuard?.unregister(_reloadOwner);
      _reloadGuard = guard;
      guard?.register(_reloadOwner, () => mounted ? reloadBlockers : const {});
    }
  }

  void watchReloadTextController(TextEditingController controller) {
    _reloadTextControllers.add(controller);
    controller.addListener(_reloadTextChanged);
  }

  void _reloadTextChanged() => _reloadGuard?.touch();

  Future<R> withReloadOperation<R>(Future<R> Function() operation) async {
    final lease = _reloadGuard?.beginOperation();
    try {
      return await operation();
    } finally {
      lease?.finish();
    }
  }

  @override
  void setState(VoidCallback fn) {
    super.setState(() {
      fn();
      _reloadGuard?.touch();
    });
  }

  @override
  void didUpdateWidget(covariant T oldWidget) {
    super.didUpdateWidget(oldWidget);
    _reloadGuard?.touch();
  }

  @override
  void dispose() {
    for (final controller in _reloadTextControllers) {
      controller.removeListener(_reloadTextChanged);
    }
    _reloadGuard?.unregister(_reloadOwner);
    super.dispose();
  }
}
