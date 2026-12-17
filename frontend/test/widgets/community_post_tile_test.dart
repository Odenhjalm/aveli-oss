import 'dart:ui' show SemanticsAction, Tristate;

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/data/models/community_post.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/features/community/presentation/community_post_tile.dart';

import '../features/community/profile_window_test_fixtures.dart';


class _FakeProfileWindowApi implements ProfileWindowApi {
  final List<String> fetched = <String>[];

  @override
  Future<ProfileWindow> fetch(String userId) async {
    fetched.add(userId);
    return ProfileWindow.fromResponse(<String, Object?>{
      'user_id': userId,
      'state': 'active',
      'display_name': 'Anna Andersson',
      'photo_url': null,
      'bio': 'Jag arbetar med healing sedan 2019.',
      'teacher': null,
      'sections': <String>['identity', 'badges'],
      'self_view': false,
      'badges': <Object?>[
        <String, Object?>{
          'kind': 'course',
          'achievement_id': '10000000-0000-4000-8000-000000000001',
          'course_id': 'c-1',
          'course_family_id': 'f-1',
          'title': 'Tarot 1',
          'date': '2026-09-20T10:00:00+00:00',
          'label': 'Tarot 1 · 20 september 2026',
        },
      ],
      'text_bundles': <Object?>[
        <String, Object?>{
          'bundle_id': 'profile_window.v1',
          'locale': 'sv-SE',
          'version': '1',
          'hash': 'abc',
          'texts': <String, String>{
            'profile_window.close': 'Stäng',
            'profile_window.badges.title': 'Märken',
          },
        },
      ],
    });
  }
}

void main() {
  testWidgets('a tap on the post avatar opens the author\'s profile window', (
    tester,
  ) async {
    final api = _FakeProfileWindowApi();
    final post = CommunityPost(
      id: 'p-1',
      authorId: 'u-2',
      content: 'Hej communityt!',
      createdAt: DateTime.utc(2026, 9, 23),
      profile: const CommunityProfile(
        userId: 'u-2',
        displayName: 'Anna Andersson',
        photoUrl: null,
      ),
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...windowReadOverrides(),
          profileWindowApiProvider.overrideWithValue(api),
          profileWindowAvailableProvider.overrideWithValue(true),
        ],
        child: MaterialApp(
          home: Scaffold(body: CommunityPostTile(post: post)),
        ),
      ),
    );
    expect(find.text('Hej communityt!'), findsOneWidget);
    final data = tester.getSemantics(
      find.byKey(const ValueKey<String>('profile-window-trigger-u-2')),
    ).getSemanticsData();
    expect(data.label, 'Anna Andersson');
    expect(data.flagsCollection.isButton, isTrue);
    expect(data.flagsCollection.isFocused, isNot(Tristate.none));
    expect(data.hasAction(SemanticsAction.tap), isTrue);
    await tester.tap(find.byKey(const ValueKey<String>('feed-post-avatar-p-1')));
    await tester.pumpAndSettle();
    expect(api.fetched, <String>['u-2']);
    expect(find.byKey(const ValueKey<String>('profile-window')), findsOneWidget);
    expect(find.text('Jag arbetar med healing sedan 2019.'), findsOneWidget);
    expect(find.text('Tarot 1 · 20 september 2026'), findsOneWidget);
  });
}
