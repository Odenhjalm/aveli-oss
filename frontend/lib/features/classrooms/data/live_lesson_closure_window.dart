library;

enum ClosureWindowState {
  offered,

  alreadyRemoved,

  noConversation,

  notOffered,
}

ClosureWindowState _stateFromWire(Object? value) {
  switch (value) {
    case 'offered':
      return ClosureWindowState.offered;
    case 'already_removed':
      return ClosureWindowState.alreadyRemoved;
    case 'no_conversation':
      return ClosureWindowState.noConversation;
    default:
      return ClosureWindowState.notOffered;
  }
}

class ClosureWindowText {
  const ClosureWindowText(this._texts);

  static const String bundleId = 'live_lesson_closure.window.v1';

  final Map<String, String> _texts;

  static const ClosureWindowText empty = ClosureWindowText(<String, String>{});

  String? textOrNull(String textId) => _texts[textId];

  bool get isEmpty => _texts.isEmpty;

  static ClosureWindowText parse(Object? raw) {
    if (raw is! List) return empty;
    for (final entry in raw) {
      if (entry is! Map) continue;
      if (entry['bundle_id'] != bundleId) continue;
      final texts = entry['texts'];
      if (texts is! Map) continue;
      final resolved = <String, String>{};
      texts.forEach((key, value) {
        if (key is String && value is String) resolved[key] = value;
      });
      return ClosureWindowText(resolved);
    }
    return empty;
  }
}

class ClosureWindowTextIds {
  const ClosureWindowTextIds._();

  static const String title = 'live_lesson_closure.window.title';
  static const String intro = 'live_lesson_closure.window.intro';
  static const String empty = 'live_lesson_closure.window.empty';
  static const String notPromotable = 'live_lesson_closure.window.not_promotable';
  static const String save = 'live_lesson_closure.window.save';
  static const String dismiss = 'live_lesson_closure.window.dismiss';
  static const String removedTitle = 'live_lesson_closure.window.removed_title';
  static const String removedBody = 'live_lesson_closure.window.removed_body';
  static const String expiredBody = 'live_lesson_closure.window.expired_body';
  static const String savedNone = 'live_lesson_closure.window.saved_none';
  static const String savedOne = 'live_lesson_closure.window.saved_one';
  static const String savedMany = 'live_lesson_closure.window.saved_many';
  static const String failed = 'live_lesson_closure.window.failed';
}

class ClosureWindowItem {
  const ClosureWindowItem({
    required this.messageId,
    required this.messageSequence,
    required this.promotable,
    this.authorDisplayName,
    this.messageBody,
  });

  final String messageId;
  final int messageSequence;

  final bool promotable;

  final String? authorDisplayName;
  final String? messageBody;

  static ClosureWindowItem? tryParse(Object? raw) {
    if (raw is! Map) return null;
    final messageId = raw['message_id'];
    final sequence = raw['message_sequence'];
    if (messageId is! String || messageId.trim().isEmpty) return null;
    if (sequence is! int) return null;
    final displayName = raw['author_display_name'];
    final body = raw['message_body'];
    return ClosureWindowItem(
      messageId: messageId,
      messageSequence: sequence,
      promotable: raw['promotable'] == true,
      authorDisplayName: displayName is String ? displayName : null,
      messageBody: body is String ? body : null,
    );
  }
}

class ClosureWindow {
  const ClosureWindow({
    required this.gatheringId,
    required this.state,
    this.items = const <ClosureWindowItem>[],
    this.targetClassroomId,
    this.text = ClosureWindowText.empty,
  });

  final String gatheringId;
  final ClosureWindowState state;

  final List<ClosureWindowItem> items;

  final String? targetClassroomId;

  final ClosureWindowText text;

  bool get isOffered => state == ClosureWindowState.offered;

  Iterable<ClosureWindowItem> get promotableItems =>
      items.where((item) => item.promotable);

  static ClosureWindow parse(Object? raw) {
    if (raw is! Map) {
      throw StateError('closure window returned no payload');
    }
    final gatheringId = raw['gathering_id'];
    if (gatheringId is! String || gatheringId.trim().isEmpty) {
      throw StateError('closure window returned no gathering');
    }
    final rawItems = raw['items'];
    final items = <ClosureWindowItem>[];
    if (rawItems is List) {
      for (final entry in rawItems) {
        final item = ClosureWindowItem.tryParse(entry);
        if (item != null) items.add(item);
      }
    }
    final target = raw['target_classroom_id'];
    return ClosureWindow(
      gatheringId: gatheringId,
      state: _stateFromWire(raw['state']),
      items: List<ClosureWindowItem>.unmodifiable(items),
      targetClassroomId: target is String ? target : null,
      text: ClosureWindowText.parse(raw['text_bundles']),
    );
  }
}

class ClosureWindowSaveResult {
  const ClosureWindowSaveResult({
    required this.savedCount,
    required this.contentsRemoved,
    this.refusedMessageIds = const <String>[],
  });

  final int savedCount;

  final bool contentsRemoved;

  final List<String> refusedMessageIds;

  static ClosureWindowSaveResult parse(Object? raw) {
    if (raw is! Map) {
      throw StateError('closure window save returned no payload');
    }
    final refused = raw['refused_message_ids'];
    return ClosureWindowSaveResult(
      savedCount: raw['saved_count'] is int ? raw['saved_count'] as int : 0,
      contentsRemoved: raw['contents_removed'] == true,
      refusedMessageIds: refused is List
          ? List<String>.unmodifiable(refused.whereType<String>())
          : const <String>[],
    );
  }
}
