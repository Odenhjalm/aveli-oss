import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_reload_guard.dart';

void main() {
  test('unreadable owner denies reload without throwing from the surface', () {
    final guard = LiveClassroomReloadGuard();
    guard.register(Object(), () => throw StateError('unknown owner'));
    expect(guard.blockers, {LiveClassroomReloadBlocker.unknown});
    expect(guard.beginReload(), isNull);
    guard.dispose();
  });
  test('reads current owners and rejects edit then revert during cleanup', () {
    final guard = LiveClassroomReloadGuard();
    var dirty = false;
    final owner = Object();
    guard.register(owner, () => {if (dirty) LiveClassroomReloadBlocker.draft});
    final ticket = guard.beginReload()!;
    expect(ticket.isCurrent, isTrue);
    dirty = true;
    guard.touch();
    dirty = false;
    guard.touch();
    expect(ticket.isCurrent, isFalse);
    ticket.finish();
    expect(guard.canReload, isTrue);
    guard.dispose();
  });
  test('late operation release cannot clear another or remounted owner', () {
    final guard = LiveClassroomReloadGuard();
    final old = Object();
    final current = Object();
    guard.register(old, () => {});
    final oldOperation = guard.beginOperation();
    guard.unregister(old);
    guard.register(current, () => {LiveClassroomReloadBlocker.draft});
    final currentOperation = guard.beginOperation();
    oldOperation.finish();
    oldOperation.finish();
    expect(guard.canReload, isFalse);
    guard.unregister(current);
    expect(guard.canReload, isFalse);
    currentOperation.finish();
    expect(guard.canReload, isTrue);
    guard.dispose();
  });
  test('lesson intent invalidates reload before first asynchronous work', () {
    final guard = LiveClassroomReloadGuard();
    final ticket = guard.beginReload()!;
    final lesson = guard.beginOperation();
    expect(ticket.isCurrent, isFalse);
    lesson.finish();
    expect(ticket.isCurrent, isFalse);
    ticket.finish();
    expect(guard.canReload, isTrue);
    guard.dispose();
  });
  test(
    'fresh reader can block without a rebuild and only one reload is admitted',
    () {
      final guard = LiveClassroomReloadGuard();
      var live = false;
      guard.register(
        Object(),
        () => {if (live) LiveClassroomReloadBlocker.live},
      );
      final ticket = guard.beginReload()!;
      expect(guard.beginReload(), isNull);
      live = true;
      expect(ticket.isCurrent, isFalse);
      ticket.finish();
      expect(guard.canReload, isFalse);
      guard.dispose();
    },
  );
  test(
    'disposal invalidates ticket and tolerates late operation completion',
    () {
      final guard = LiveClassroomReloadGuard();
      final ticket = guard.beginReload()!;
      final lease = guard.beginOperation();
      guard.dispose();
      expect(ticket.isCurrent, isFalse);
      ticket.finish();
      lease.finish();
      expect(guard.canReload, isFalse);
    },
  );
}
