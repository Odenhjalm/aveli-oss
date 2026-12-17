import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart' show apiClientProvider;
import 'package:aveli/features/classrooms/data/live_lesson_closure_window.dart';

class LiveLessonClosureWindowRepository {
  LiveLessonClosureWindowRepository(this._client);

  final ApiClient _client;

  Future<ClosureWindow> readWindow({required String gatheringId}) async {
    final encoded = Uri.encodeComponent(gatheringId.trim());
    final response = await _client.raw.get<Object?>(
      '/studio/gatherings/$encoded/closure-window',
    );
    return ClosureWindow.parse(response.data);
  }

  Future<ClosureWindow> openWindow({required String gatheringId}) async {
    final encoded = Uri.encodeComponent(gatheringId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/gatherings/$encoded/closure-window/open',
    );
    return ClosureWindow.parse(response.data);
  }

  Future<ClosureWindowSaveResult> save({
    required String gatheringId,
    required List<String> savedMessageIds,
  }) async {
    final encoded = Uri.encodeComponent(gatheringId.trim());
    final response = await _client.raw.post<Object?>(
      '/studio/gatherings/$encoded/closure-window/save',
      data: <String, Object?>{'saved_message_ids': savedMessageIds},
    );
    return ClosureWindowSaveResult.parse(response.data);
  }
}

final liveLessonClosureWindowRepositoryProvider =
    Provider<LiveLessonClosureWindowRepository>((ref) {
      return LiveLessonClosureWindowRepository(ref.watch(apiClientProvider));
    });
