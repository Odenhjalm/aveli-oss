import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'recipient_models.dart';
import 'recipient_repository.dart';

final recipientRepositoryProvider = Provider<RecipientRepository>((ref) {
  ref.watch(authSessionScopeProvider.select((s) => s.cacheKey));
  return RecipientRepository(ref.watch(apiClientProvider).raw);
});

class RecipientTarget {
  const RecipientTarget(this.kind, [this.ref, this.rebooksBookingRef]);
  final String kind;
  final String? ref, rebooksBookingRef;
  @override
  bool operator ==(Object other) =>
      other is RecipientTarget &&
      other.kind == kind &&
      other.ref == ref &&
      other.rebooksBookingRef == rebooksBookingRef;
  @override
  int get hashCode => Object.hash(kind, ref, rebooksBookingRef);
  @override
  String toString() => 'RecipientTarget';
}

class RecipientController extends ChangeNotifier {
  RecipientController(this.repository, this.target, this.session);
  final RecipientRepository repository;
  RecipientTarget target;
  String? session;
  SurfaceTextBundle? bootstrap, text;
  RecipientProjection? data, result;
  RecipientResponse? response;
  final List<RecipientProjection> pages = [];
  RecipientFailure? error;
  String? notice;
  bool loading = false, busy = false, foreground = true;
  RecipientCommand? _pending;
  RecipientCommand? get pending => _pending;
  String? _outcomeId;
  bool get unresolved => _pending != null || _outcomeId != null;
  int _epoch = 0;
  bool _disposed = false;
  CancelToken? _cancel;
  Timer? _phoneExpiry;

  bool _current(int epoch) => !_disposed && foreground && epoch == _epoch;
  void _clear() {
    _epoch++;
    _cancel?.cancel();
    _cancel = null;
    _phoneExpiry?.cancel();
    _phoneExpiry = null;
    data = null;
    response = null;
    result = null;
    pages.clear();
    error = null;
    notice = null;
    busy = false;
    loading = false;
  }

  void bind(RecipientTarget next, String? nextSession) {
    if (target == next && session == nextSession) return;
    _clear();
    _pending = null;
    _outcomeId = null;
    target = next;
    session = nextSession;
    notifyListeners();
    unawaited(load());
  }

  void lifecycle(bool active) {
    if (foreground == active) return;
    foreground = active;
    _clear();
    notifyListeners();
    if (active) {
      if (unresolved) {
        unawaited(resolve());
      } else {
        unawaited(load());
      }
    }
  }

  Future<void> load({String? cursor}) async {
    if (!foreground || _disposed || busy || unresolved) return;
    final previous = cursor == null ? <RecipientProjection>[] : [...pages];
    _clear();
    pages.addAll(previous);
    loading = true;
    final epoch = _epoch, cancel = _cancel = CancelToken();
    notifyListeners();
    try {
      final boot = bootstrap ?? await repository.bootstrap(cancelToken: cancel);
      if (!_current(epoch)) return;
      bootstrap = boot;
      if (session == null) {
        loading = false;
        notifyListeners();
        return;
      }
      final RecipientRead<RecipientProjection> read = switch (target.kind) {
        'invitation' => await repository.invitation(
          target.ref!,
          cursor: cursor,
          rebooksBookingRef: target.rebooksBookingRef,
          cancelToken: cancel,
        ),
        'bookings' => await repository.bookings(
          cursor: cursor,
          cancelToken: cancel,
        ),
        'booking' => await repository.booking(target.ref!, cancelToken: cancel),
        'response' => await repository.response(
          target.ref!,
          cancelToken: cancel,
        ),
        'receipt' => await repository.receipt(target.ref!, cancelToken: cancel),
        _ => throw const RecipientFailure(technical: true),
      };
      if (!_current(epoch)) return;
      data = read.data;
      text = read.text;
      if (read.data is RecipientInvitation && pages.isNotEmpty) {
        final prior = (pages.last as RecipientInvitation).terms;
        final current = (read.data as RecipientInvitation).terms;
        if (prior?.id != current?.id || prior?.hash != current?.hash) {
          await load();
          return;
        }
      }
      pages.add(read.data);
      if (read.data is RecipientResponse) {
        response = read.data as RecipientResponse;
      }
      if (read.data is RecipientBooking) {
        final booking = read.data as RecipientBooking;
        if (booking.termsReceipt != null) notifyListeners();
        try {
          final ownResponse = await repository.response(
            booking.ref,
            cancelToken: cancel,
          );
          if (!_current(epoch)) return;
          response = ownResponse.data;
          text = ownResponse.text;
        } on RecipientFailure catch (failure) {
          if (!_current(epoch)) return;
          if (failure.entryDenied || booking.termsReceipt == null) rethrow;
          error = failure;
        }
      }
      _scheduleContactExpiry(epoch);
      loading = false;
      notifyListeners();
    } on Object catch (e) {
      if (!_current(epoch)) return;
      data = null;
      response = null;
      pages.clear();
      loading = false;
      error = e is RecipientFailure
          ? e
          : const RecipientFailure(technical: true);
      notifyListeners();
    }
  }

  void _scheduleContactExpiry(int epoch) {
    final deadlines = <DateTime>[];
    for (final page in pages) {
      final bookings = page is RecipientBooking
          ? [page]
          : page is RecipientBookingList
          ? page.items
          : <RecipientBooking>[];
      for (final booking in bookings) {
        final until = booking.phone?.visibleUntil;
        if (until != null && until.isAfter(DateTime.now())) {
          deadlines.add(until);
        }
      }
    }
    if (deadlines.isEmpty) return;
    deadlines.sort();
    _phoneExpiry = Timer(deadlines.first.difference(DateTime.now()), () {
      if (!_current(epoch)) return;
      data = null;
      response = null;
      pages.clear();
      notifyListeners();
      if (!unresolved) unawaited(load());
    });
  }

  Future<void> send(RecipientCommand command) async {
    if (!foreground ||
        session == null ||
        busy ||
        _outcomeId != null ||
        (_pending != null && !identical(_pending, command))) {
      return;
    }
    _pending = command;
    busy = true;
    error = null;
    final epoch = _epoch;
    final cancel = _cancel = CancelToken();
    notifyListeners();
    try {
      final read = await repository.send(command, cancelToken: cancel);
      if (!_current(epoch)) return;
      _pending = null;
      _outcomeId = null;
      busy = false;
      result = read.data;
      text = read.text;
      if (read.data is RecipientBooking) {
        target = RecipientTarget(
          'booking',
          (read.data as RecipientBooking).ref,
        );
      }
      final recorded = result;
      await load();
      if (!_disposed &&
          session != null &&
          error?.entryDenied != true &&
          epoch + 1 == _epoch) {
        result = recorded;
      }
      notifyListeners();
    } on Object catch (e) {
      if (!_current(epoch)) return;
      busy = false;
      if (e is RecipientUnknownOutcome) {
        error = const RecipientFailure(technical: true);
      } else {
        error = e is RecipientFailure
            ? e
            : const RecipientFailure(technical: true);
        if (error?.entryDenied == true) _outcomeId = command.id;
        _pending = null;
        result = null;
        data = null;
        response = null;
        pages.clear();
        if (command.kind == 'book' &&
            (error?.code == 'practice_terms_changed' ||
                error?.code == 'practice_terms_required')) {
          final message = error?.message;
          await load();
          if (!_current(epoch + 1)) return;
          if (error == null) notice = message;
        }
      }
      notifyListeners();
    }
  }

  Future<void> retryCommand() async {
    final command = _pending;
    if (command != null) {
      await send(command);
    } else {
      await resolve();
    }
  }

  Future<void> resolve() async {
    final commandId = _pending?.id ?? _outcomeId;
    if (commandId == null || busy || session == null || !foreground) return;
    busy = true;
    final epoch = _epoch;
    notifyListeners();
    try {
      final read = await repository.command(
        commandId,
        cancelToken: _cancel = CancelToken(),
      );
      if (!_current(epoch)) return;
      if (read.data.id != commandId) {
        throw const RecipientFailure(technical: true);
      }
      _pending = null;
      _outcomeId = null;
      busy = false;
      if (read.data.resourceRef case final ref?) {
        target = RecipientTarget('booking', ref);
      }
      final receipt = read.data.receipt;
      await load();
      if (!_disposed && error?.entryDenied != true && epoch + 1 == _epoch) {
        result = receipt;
      }
      notifyListeners();
    } on Object catch (e) {
      if (!_current(epoch)) return;
      busy = false;
      error = e is RecipientFailure
          ? e
          : const RecipientFailure(technical: true);
      if (error?.entryDenied == true) {
        _outcomeId = commandId;
        _pending = null;
        result = null;
        data = null;
        response = null;
        pages.clear();
      }
      notifyListeners();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _clear();
    _pending = null;
    _outcomeId = null;
    super.dispose();
  }
}
