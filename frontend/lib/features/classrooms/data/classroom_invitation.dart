import 'package:flutter_riverpod/flutter_riverpod.dart';

typedef ClassroomInvitation = ({String classroomId, String lessonId});

final classroomInvitationProvider = StateProvider<ClassroomInvitation?>(
  (ref) => null,
);

final _id = RegExp(r'^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$');

ClassroomInvitation? invitedClassroomFromUri(Uri uri) {
  final parts = uri.pathSegments;
  final lesson = uri.queryParameters['live_lesson'];
  if (parts.length != 2 ||
      parts.first != 'classrooms' ||
      !_id.hasMatch(parts.last) ||
      lesson == null ||
      !_id.hasMatch(lesson)) {
    return null;
  }
  return (classroomId: parts.last, lessonId: lesson);
}

bool isLiveInvitationUri(Uri uri) =>
    !uri.hasScheme &&
    !uri.hasAuthority &&
    (invitedClassroomFromUri(uri) != null ||
        (uri.path == '/invitations' &&
            _id.hasMatch(uri.queryParameters['live_lesson'] ?? '')));

String? nativeLessonInvitationLocation(Uri url) {
  final webLink = url.scheme == 'https' && url.host == 'app.example.invalid';
  final appLink = url.scheme == 'avelilesson' && url.host == 'open';
  if ((!webLink && !appLink) || url.userInfo.isNotEmpty || url.hasPort) {
    return null;
  }

  final Uri? route;
  if (url.hasFragment) {
    if (!webLink || url.path != '/' || url.hasQuery) return null;
    route = Uri.tryParse(url.fragment);
  } else {
    route = Uri(path: url.path, query: url.query);
  }
  if (route == null || route.hasFragment || !isLiveInvitationUri(route)) {
    return null;
  }
  final lessons = route.queryParametersAll['live_lesson']!;
  if (lessons.length != 1) return null;
  return Uri(
    path: route.path,
    queryParameters: {'live_lesson': lessons.single},
  ).toString();
}

String invitedClassroomLocation(String classroomId, String lessonId) => Uri(
  pathSegments: ['', 'classrooms', classroomId],
  queryParameters: {'live_lesson': lessonId},
).toString();

extension ClassroomInvitationPaths on ClassroomInvitation? {
  String? lessonFor(String room) =>
      this?.classroomId == room ? this?.lessonId : null;

  String endpoint(String room, String ordinary, String invited) {
    final lesson = lessonFor(room);
    return lesson == null
        ? '/classrooms/${Uri.encodeComponent(room)}/$ordinary'
        : '/classrooms/live-invitations/${Uri.encodeComponent(lesson)}/$invited';
  }
}
