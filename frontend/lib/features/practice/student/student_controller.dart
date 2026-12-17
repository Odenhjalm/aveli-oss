import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'student_models.dart';
import 'student_repository.dart';

class StudentController extends ChangeNotifier {
  StudentController({
    required this.repository,
    required this.familyId,
    required this.roundRef,
    required this.session,
  });
  final StudentRepository repository;
  final String familyId, roundRef, session;
  SurfaceTextBundle? text;
  StudentWorkspace? workspace;
  StudentRequirements? requirements;
  StudentTemplate? template;
  StudentContact? contact;
  StudentLink? link;
  StudentSlots? slots;
  StudentBookings? bookings;
  StudentReflection? report;
  List<StudentSlot> slotItems = const [];
  List<StudentBooking> bookingItems = const [];
  StudentFailure? failure;
  String? receipt;
  bool loading = false, busy = false;
  int _epoch = 0, reportEpoch = 0;
  bool _alive = true;
  CancelToken? _cancel;
  StudentCommand? _pending;
  String? _pendingKind;
  String? get pendingCommandId => _pending?.id;
  bool get hasPending => _pending != null;
  bool _current(int epoch) => _alive && epoch == _epoch;
  void _notify() {
    if (_alive) notifyListeners();
  }

  void _clearPrivate() {
    workspace = null;
    requirements = null;
    template = null;
    contact = null;
    link = null;
    slots = null;
    bookings = null;
    report = null;
    slotItems = const [];
    bookingItems = const [];
    reportEpoch++;
  }

  void clear() {
    _epoch++;
    _cancel?.cancel();
    _cancel = null;
    _pending = null;
    _pendingKind = null;
    _clearPrivate();
    failure = null;
    receipt = null;
    loading = false;
    busy = false;
    _notify();
  }

  Future<void> load() async {
    if (!_alive || busy || hasPending) return;
    final epoch = ++_epoch;
    _cancel?.cancel();
    final cancel = _cancel = CancelToken();
    _clearPrivate();
    failure = null;
    loading = true;
    _notify();
    try {
      final bootstrap = text ?? await repository.bootstrap(cancelToken: cancel);
      if (!_current(epoch)) return;
      text = bootstrap;
      final w = await repository.workspace(
        familyId,
        roundRef,
        cancelToken: cancel,
      );
      final r = await repository.requirements(
        familyId,
        roundRef,
        w.versionRef,
        cancelToken: cancel,
      );
      final t = await repository.template(
        familyId,
        roundRef,
        w.versionRef,
        r.templateRef,
        cancelToken: cancel,
      );
      final c = await repository.contact(cancelToken: cancel);
      final l = await repository.link(familyId, roundRef, cancelToken: cancel);
      final s = await repository.slots(familyId, roundRef, cancelToken: cancel);
      final b = await repository.bookings(roundRef, cancelToken: cancel);
      if (!_current(epoch)) return;
      workspace = w;
      requirements = r;
      template = t;
      contact = c;
      link = l;
      slots = s;
      slotItems = s.items;
      bookings = b;
      bookingItems = b.items;
    } on StudentFailure catch (error) {
      if (!_current(epoch)) return;
      _clearPrivate();
      failure = error;
    } catch (_) {
      if (!_current(epoch)) return;
      _clearPrivate();
      failure = const StudentFailure(technical: true);
    } finally {
      if (_current(epoch)) {
        loading = false;
        _notify();
      }
    }
  }

  Future<void> loadMore({required bool bookingList}) async {
    if (busy || hasPending || loading || workspace == null) return;
    final cursor = bookingList ? bookings?.cursor : slots?.cursor;
    if (cursor == null) return;
    final epoch = _epoch;
    busy = true;
    failure = null;
    _notify();
    try {
      if (bookingList) {
        final next = await repository.bookings(
          roundRef,
          cursor: cursor,
          cancelToken: _cancel,
        );
        if (!_current(epoch)) return;
        final merged = {
          for (final b in bookingItems) b.ref: b,
          for (final b in next.items) b.ref: b,
        };
        bookings = next;
        bookingItems = List.unmodifiable(merged.values);
      } else {
        final next = await repository.slots(
          familyId,
          roundRef,
          cursor: cursor,
          cancelToken: _cancel,
        );
        if (!_current(epoch)) return;
        final merged = {
          for (final s in slotItems) s.ref: s,
          for (final s in next.items) s.ref: s,
        };
        slots = next;
        slotItems = List.unmodifiable(merged.values);
      }
    } on StudentFailure catch (error) {
      if (!_current(epoch)) return;
      _clearPrivate();
      failure = error;
    } finally {
      if (_current(epoch)) {
        busy = false;
        _notify();
      }
    }
  }

  Future<void> openReport(StudentBooking booking) async {
    if (busy ||
        hasPending ||
        template == null ||
        studentAction(booking.actions, 'view_booking') == null) {
      return;
    }
    final epoch = _epoch;
    final originalTemplate = template!;
    busy = true;
    report = null;
    reportEpoch++;
    failure = null;
    _notify();
    try {
      await repository.booking(booking.ref, roundRef, cancelToken: _cancel);
      final value = await repository.reflection(
        booking.ref,
        roundRef,
        originalTemplate,
        cancelToken: _cancel,
      );
      if (!_current(epoch)) return;
      report = value;
    } on StudentFailure catch (error) {
      if (!_current(epoch)) return;
      _clearPrivate();
      failure = error;
    } finally {
      if (_current(epoch)) {
        busy = false;
        _notify();
      }
    }
  }

  Future<void> submit(StudentCommand command, String resourceKind) async {
    if (busy || loading || _pending != null || workspace == null) return;
    _pending = command;
    _pendingKind = resourceKind;
    await retry();
  }

  Future<void> retry() async {
    final command = _pending;
    if (!_alive || busy || command == null) return;
    final epoch = _epoch;
    busy = true;
    failure = null;
    receipt = null;
    _notify();
    try {
      final response = await repository.execute(command, cancelToken: _cancel);
      if (!_current(epoch)) return;
      switch (_pendingKind) {
        case 'reflection':
          final current = report;
          if (current == null) {
            throw const StudentFailure(technical: true, uncertain: true);
          }
          report = StudentReflection(
            response,
            template: current.template,
            bookingRef: current.booking,
            roundRef: roundRef,
          );
          reportEpoch++;
          receipt = report!.presentation.optional('status');
        case 'contact':
          contact = StudentContact(response);
          receipt = contact!.presentation.optional('status');
        case 'link':
          link = StudentLink(response, familyId: familyId, roundRef: roundRef);
          receipt = link!.presentation.optional('status');
        case 'slot':
          final slot = StudentSlot(studentData(response), roundRef);
          slotItems = List.unmodifiable(
            {
              ...{for (final item in slotItems) item.ref: item},
              slot.ref: slot,
            }.values,
          );
          receipt = slot.presentation.text('body');
        case 'booking':
          final booking = StudentBooking(studentData(response), roundRef);
          bookingItems = List.unmodifiable(
            {
              ...{for (final item in bookingItems) item.ref: item},
              booking.ref: booking,
            }.values,
          );
          receipt = booking.presentation.text('body');
          if (report?.booking == booking.ref) {
            report = null;
            reportEpoch++;
          }
        default:
          throw const StudentFailure(technical: true, uncertain: true);
      }
      _pending = null;
      _pendingKind = null;
    } on StudentFailure catch (error) {
      if (!_current(epoch)) return;
      failure = error;
      if (!error.uncertain) {
        _pending = null;
        _pendingKind = null;
      }
      if (error.denied) _clearPrivate();
    } catch (_) {
      if (!_current(epoch)) return;
      failure = const StudentFailure(technical: true, uncertain: true);
    } finally {
      if (_current(epoch)) {
        busy = false;
        _notify();
      }
    }
  }

  Future<void> resolvePending() async {
    final command = _pending;
    if (command == null || busy) return;
    final epoch = _epoch;
    busy = true;
    failure = null;
    _notify();
    try {
      final value = await repository.commandReceipt(
        command.id,
        cancelToken: _cancel,
      );
      if (!_current(epoch)) return;
      if (value.resourceKind != _pendingKind) {
        throw const StudentFailure(technical: true);
      }
      receipt = value.message;
      _pending = null;
      _pendingKind = null;
      busy = false;
      await load();
    } on StudentFailure catch (error) {
      if (!_current(epoch)) return;
      failure = error;
      if (error.denied && !error.commandMissing) {
        _pending = null;
        _pendingKind = null;
        _clearPrivate();
      }
    } finally {
      if (_current(epoch)) {
        busy = false;
        _notify();
      }
    }
  }

  @override
  void dispose() {
    _alive = false;
    _epoch++;
    _cancel?.cancel();
    _pending = null;
    _clearPrivate();
    super.dispose();
  }
}
