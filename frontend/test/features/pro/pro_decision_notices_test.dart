import 'package:aveli/api/api_client.dart';
import 'package:aveli/features/community/application/community_providers.dart';
import 'package:aveli/features/community/data/notifications_repository.dart';
import 'package:aveli/features/pro/member/pro_decision_notices.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

class _Client extends Mock implements ApiClient {}

class _Repo extends NotificationsRepository {
  _Repo(this.unread) : super(_Client());
  final List<ProDecisionNotice> unread;
  final read = <String>[];
  bool fail = false;

  @override
  Future<List<ProDecisionNotice>> proDecisions() async => [
    for (final n in unread)
      if (!read.contains(n.id)) n,
  ];

  @override
  Future<NotificationHeaderItem> markRead(String id) async {
    if (fail) throw StateError('offline');
    read.add(id);
    return NotificationHeaderItem(
      id: id,
      title: 't',
      subtitle: null,
      ctaLabel: null,
      ctaUrl: null,
    );
  }
}

const stop = ProDecisionNotice(
  id: 'n1',
  title: 'Aveli Pro är stoppat för ditt konto',
  body: 'Du har lovat ett resultat. Avelis uppföranderegler tillåter inte det.',
  readLabel: 'Jag har läst beslutet',
);

Future<void> pump(WidgetTester tester, _Repo repo) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [notificationsRepositoryProvider.overrideWithValue(repo)],
      child: const MaterialApp(home: Scaffold(body: ProDecisionNotices())),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('the decision stays until the member has read it', (
    tester,
  ) async {
    final repo = _Repo([stop]);
    await pump(tester, repo);
    expect(find.text('Aveli Pro är stoppat för ditt konto'), findsOneWidget);
    expect(find.textContaining('Du har lovat ett resultat.'), findsOneWidget);

    await tester.tap(find.text('Jag har läst beslutet'));
    await tester.pumpAndSettle();
    expect(repo.read, ['n1']);
    expect(find.byKey(const Key('pro-decision-n1')), findsNothing);
  });

  testWidgets('a failed read keeps the decision on screen', (tester) async {
    final repo = _Repo([stop])..fail = true;
    await pump(tester, repo);
    await tester.tap(find.text('Jag har läst beslutet'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('pro-decision-n1')), findsOneWidget);
  });

  testWidgets('no decision shows nothing', (tester) async {
    await pump(tester, _Repo(const []));
    expect(find.byType(Card), findsNothing);
  });

  test('a decision parses from the server read', () {
    final notice = ProDecisionNotice.fromJson({
      'id': 'n2',
      'title': 'Stoppet för Aveli Pro är hävt',
      'body': 'Avelis granskning har hävt stoppet.',
      'read_label': 'Jag har läst beslutet',
    });
    expect(notice.readLabel, 'Jag har läst beslutet');
  });
}
