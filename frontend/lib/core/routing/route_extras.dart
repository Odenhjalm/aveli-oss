export 'package:aveli/features/practice/data/staff_practice_report.dart'
    show StaffPracticeReportTarget;

class MessagesRouteArgs {
  const MessagesRouteArgs({required this.kind, required this.id});

  final String kind;

  final String id;
}

class CourseEditorRouteArgs {
  const CourseEditorRouteArgs({this.courseId});

  final String? courseId;
}

class StudioAssessmentWindowRouteArgs {
  const StudioAssessmentWindowRouteArgs({this.courseTitle});

  final String? courseTitle;
}

class CourseIntroRouteArgs {
  const CourseIntroRouteArgs({this.courseId, this.title});

  final String? courseId;
  final String? title;
}

class CommunityRouteArgs {
  const CommunityRouteArgs({this.initialTab});

  final String? initialTab;
}

class ChatRouteArgs {
  const ChatRouteArgs({required this.peerId, this.displayName});

  final String peerId;
  final String? displayName;
}
