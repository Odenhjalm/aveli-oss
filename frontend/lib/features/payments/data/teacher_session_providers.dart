import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'teacher_session_repository.dart';
import 'seller_directory_repository.dart';

final teacherSessionRepositoryProvider = Provider<TeacherSessionRepository>((
  ref,
) {
  ref.watch(authSessionScopeProvider.select((s) => s.cacheKey));
  return TeacherSessionRepository(ref.watch(apiClientProvider).raw);
});

final bookingEntryOpenProvider = FutureProvider<bool>((ref) async {
  final session = ref.watch(authSessionScopeProvider);
  if (!session.isAuthenticated) return false;
  final directory = ref.watch(sellerDirectoryRepositoryProvider);
  final company = ref.watch(teacherSessionRepositoryProvider);
  var active = true;
  ref.onDispose(() => active = false);
  bool current() => active && ref.read(authSessionScopeProvider) == session &&
      identical(directory, ref.read(sellerDirectoryRepositoryProvider)) &&
      identical(company, ref.read(teacherSessionRepositoryProvider));
  try {
    await directory.sellers();
    return current();
  } catch (_) {
    if (!current()) return false;
    try {
      final own = await company.companyCalendar();
      return current() && (own['visible'] == true || own['can_manage'] == true ||
          (own['bookings'] as List).isNotEmpty);
    } catch (_) {
      return false;
    }
  }
});

final bookingCaseQueueAskedProvider = Provider<bool>((ref) {
  return ref.watch(
    authControllerProvider.select((auth) => auth.entryState?.isAdmin == true),
  );
});
