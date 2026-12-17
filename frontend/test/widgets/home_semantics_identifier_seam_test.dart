import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/widgets/home_classrooms_section.dart';

HomeEntryClassroom _classroom(int i, {bool canOpen = true}) {
  return HomeEntryClassroom(
    classroomId: 'classroom-$i',
    courseGroupId: 'group-$i',
    title: 'Klassrum nummer $i',
    visibility: 'visible',
    orderIndex: i,
    authorizedCourseCount: 1,
    notificationIndicator: const HomeEntryClassroomNotificationIndicator(
      state: 'none',
      count: 0,
      reasonCode: 'none',
    ),
    action: HomeEntryClassroomAction(
      type: canOpen ? 'open_classroom' : 'unavailable',
      classroomId: 'classroom-$i',
      route: '/classrooms/classroom-$i',
    ),
  );
}

void main() {
  Future<void> pump(WidgetTester tester, List<HomeEntryClassroom> rooms) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: HomeClassroomsSection(classrooms: rooms),
          ),
        ),
      ),
    );
    await tester.pump();
  }

  testWidgets(
    'collapsed by default: the toggle is present, the cards are not',
    (tester) async {
      final handle = tester.ensureSemantics();
      await pump(tester, [for (var i = 0; i < 5; i++) _classroom(i)]);

      expect(find.bySemanticsIdentifier('home-classroom-card-0'), findsNothing);
      expect(find.bySemanticsLabel(RegExp('Klassrum')), findsWidgets);

      handle.dispose();
    },
  );

  testWidgets(
    'expanded: every classroom carries a stable, indexed identifier',
    (tester) async {
      final handle = tester.ensureSemantics();
      await pump(tester, [for (var i = 0; i < 5; i++) _classroom(i)]);

      await tester.tap(
        find.byKey(const ValueKey<String>('home-classrooms-toggle')),
      );
      await tester.pumpAndSettle();

      for (var i = 0; i < 5; i++) {
        expect(
          find.bySemanticsIdentifier('home-classroom-card-$i'),
          findsOneWidget,
          reason:
              'classroom $i must be countable without matching Swedish copy',
        );
      }

      handle.dispose();
    },
  );

  testWidgets('the identifier is additive — it does not replace the label', (
    tester,
  ) async {
    final handle = tester.ensureSemantics();
    await pump(tester, [
      _classroom(0),
      _classroom(1, canOpen: false),
      _classroom(2),
      _classroom(3),
    ]);

    await tester.tap(
      find.byKey(const ValueKey<String>('home-classrooms-toggle')),
    );
    await tester.pumpAndSettle();

    expect(find.bySemanticsIdentifier('home-classroom-card-0'), findsOneWidget);
    expect(
      find.bySemanticsLabel(RegExp('Öppna klassrummet Klassrum nummer 0')),
      findsOneWidget,
    );
    expect(find.bySemanticsIdentifier('home-classroom-card-1'), findsOneWidget);
    expect(
      find.bySemanticsLabel(
        RegExp('Klassrummet Klassrum nummer 1 är inte tillgängligt'),
      ),
      findsOneWidget,
    );

    handle.dispose();
  });

  testWidgets('no identifier carries content data', (tester) async {
    final handle = tester.ensureSemantics();
    await pump(tester, [for (var i = 0; i < 4; i++) _classroom(i)]);
    await tester.tap(
      find.byKey(const ValueKey<String>('home-classrooms-toggle')),
    );
    await tester.pumpAndSettle();

    expect(find.bySemanticsIdentifier('home-classroom-card-0'), findsOneWidget);
    expect(
      find.bySemanticsIdentifier('home-classroom-card-classroom-0'),
      findsNothing,
    );

    handle.dispose();
  });
}
