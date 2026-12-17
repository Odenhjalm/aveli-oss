import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/features/payments/data/teacher_session_repository.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/payments/data/seller_directory_repository.dart';
import 'package:aveli/features/payments/presentation/seller_directory.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';
import 'package:aveli/shared/widgets/profile_window_sheet.dart';

const directoryTexts = {
  'marketplace.list.title': 'Säljare',
  'marketplace.list.empty': 'Inga lediga sessioner matchar ditt val.',
  'marketplace.list.next': 'Nästa sida',
  'marketplace.detail.title': 'Tjänster',
  'marketplace.detail.back': 'Tillbaka',
  'marketplace.loading': 'Hämtar…',
  'marketplace.retry': 'Försök igen',
  'marketplace.error.unavailable':
      'Uppgifterna kunde inte hämtas. Försök igen.',
  'marketplace.error.not_available': 'Uppgiften är inte tillgänglig.',
  'marketplace.error.invalid': 'Kontrollera dina val och försök igen.',
  'marketplace.filter.title': 'Filtrera',
  'marketplace.filter.family': 'Ämne',
  'marketplace.filter.price': 'Högsta pris (kr)',
  'marketplace.filter.duration': 'Längd i minuter',
  'marketplace.filter.from': 'Från datum',
  'marketplace.filter.to': 'Till datum',
  'marketplace.filter.channel': 'Kanal',
  'marketplace.filter.all': 'Alla',
  'marketplace.filter.apply': 'Visa tider',
  'marketplace.filter.reset': 'Rensa filter',
  'marketplace.card.seller': 'Visa tjänster',
  'marketplace.card.next': 'Nästa lediga tid',
  'marketplace.card.offer': 'Se tid och pris',
  'marketplace.action.reserve': 'Reservera',
  'marketplace.day.choose': 'Välj dag',
  'marketplace.day.previous': 'Föregående dag',
  'marketplace.day.next': 'Nästa dag',
  'marketplace.day.zone': 'Svensk tid',
  'marketplace.card.phone': 'Telefon',
  'marketplace.seller.private': 'Privatperson',
  'marketplace.seller.trader': 'Näringsidkare',
  'marketplace.listing.title': 'Synlighet i säljarlistan',
  'marketplace.listing.current': 'Du har valt att synas i säljarlistan.',
  'marketplace.listing.hidden': 'Du har valt att inte synas i säljarlistan.',
  'marketplace.listing.unset': 'Du har inte valt att synas i säljarlistan.',
  'marketplace.listing.obsolete':
      'Informationen har ändrats. Läs den och välj på nytt.',
  'marketplace.listing.notice':
      'Vill du synas i listan över säljare? Andra medlemmar kan då se ditt visningsnamn, '
      'din profilbild, om du säljer som lärare eller Aveli Pro, dina sessioner, ämnen, priser '
      'och nästa lediga tider. För Aveli Pro visas diplomet i sessionens ämne. Du kan när '
      'som helst ta bort dig från listan. Dina tidigare bokningar finns kvar.',
  'marketplace.listing.yes': 'Ja, visa mig',
  'marketplace.listing.no': 'Visa mig inte',
  'marketplace.listing.save': 'Spara mitt val',
  'marketplace.listing.saving': 'Sparar…',
  'marketplace.listing.saved': 'Ditt val har sparats.',
  'marketplace.privacy.menu': 'Hantera vad andra ser',
  'marketplace.privacy.delist': 'Ta bort mig från säljarlistan',
  'marketplace.privacy.confirm': 'Vill du ta bort dig från säljarlistan?',
  'marketplace.privacy.body':
      'Dina tidigare bokningar finns kvar. Du kan välja att synas igen när du får sälja sessioner.',
  'marketplace.privacy.success':
      'Din begäran att sluta synas i säljarlistan är sparad.',
  'marketplace.cancel': 'Avbryt',
};

Map<String, dynamic> directoryEnvelope(Object data) => {
  'data': data,
  'texts': directoryTexts,
  'presentation': {
    'bundle_id': 'dpp.marketplace.sellers.v1',
    'locale': 'sv-SE',
  },
};
Map<String, dynamic> directoryBounds() => {
  'stockholm_today': '2026-12-01',
  'last_day': '2026-12-31',
  'horizon_ends_at': '2026-12-31T10:00:00Z',
};
Map<String, dynamic> directoryOptionJson({
  String source = 'scheduled',
  bool longer = false,
  bool reserve = true,
  String name = 'Säljaren',
  String day = '2026-12-02',
}) => {
  'source': source,
  'seller_id': 'profile-subject',
  'session_id': 'service',
  'revision_id': longer ? 'long' : 'short',
  'window_id': source == 'scheduled' ? 'window' : null,
  'slot_id': source == 'fixed' ? 's1' : null,
  'starts_at': '${day}T09:15:00Z',
  'ends_at': '$day' + (longer ? 'T10:45:00Z' : 'T10:00:00Z'),
  'stockholm_day': day,
  'title': 'Vägledning',
  'display_name': name,
  'family_title': 'Healing',
  'category_name': null,
  'duration_minutes': longer ? 90 : 45,
  'price_ore': longer ? 90000 : 50000,
  'currency': 'SEK',
  'channel': 'phone',
  'actions': reserve ? ['reserve'] : <String>[],
};
Map<String, dynamic> directoryServiceJson({
  String source = 'scheduled',
  String name = 'Säljaren',
}) => {
  'session_ref': 'service',
  'title': 'Vägledning',
  'basis': 'pro',
  'family_ref': 'family',
  'family_title': 'Healing',
  'diploma_title': 'Healing',
  'category_name': null,
  'variants': [
    {'revision_id': 'short', 'duration_minutes': 45, 'price_ore': 50000},
    if (source == 'scheduled')
      {'revision_id': 'long', 'duration_minutes': 90, 'price_ore': 90000},
  ],
  'next': directoryOptionJson(source: source, name: name),
  'actions': ['open_times'],
};
Map<String, dynamic> directoryCardJson({
  String source = 'scheduled',
  String name = 'Säljaren',
}) => {
  'seller_ref': 'opaque-seller',
  'profile_user_id': 'profile-subject',
  'display_name': name,
  'photo_url': null,
  'services': [directoryServiceJson(source: source, name: name)],
  'has_more_services': false,
  'next': directoryOptionJson(source: source, name: name),
  'actions': ['open_seller'],
};
Map<String, dynamic> directoryPageJson({
  String source = 'scheduled',
  String name = 'Säljaren',
  bool empty = false,
  String? cursor,
}) => {
  ...directoryBounds(),
  'items': empty ? [] : [directoryCardJson(source: source, name: name)],
  'next_cursor': cursor,
  'available_filters': {
    'families': [
      {'ref': 'family', 'label': 'Healing'},
    ],
    'durations_minutes': [45, 90],
    'channels': ['phone'],
    'dates': {'zone': 'Europe/Stockholm'},
  },
};
Map<String, dynamic> directoryDetailJson({
  String source = 'scheduled',
  String name = 'Säljaren',
  String? cursor,
}) => {
  ...directoryBounds(),
  'seller': directoryCardJson(source: source, name: name),
  'seller_kind': 'private_person',
  'next_cursor': cursor,
};
Map<String, dynamic> directoryOptionsJson({
  String source = 'scheduled',
  String day = '2026-12-02',
  bool reserve = true,
  String name = 'Säljaren',
  String? cursor,
}) => {
  ...directoryBounds(),
  'seller_ref': 'opaque-seller',
  'session_ref': 'service',
  'selected_day': day,
  'next_cursor': cursor,
  'options': day == '2026-12-02'
      ? [
          directoryOptionJson(source: source, name: name, reserve: reserve),
          if (source == 'scheduled')
            directoryOptionJson(
              source: source,
              name: name,
              longer: true,
              reserve: reserve,
            ),
        ]
      : [],
};

class DirectoryFake extends SellerDirectoryRepository {
  DirectoryFake({this.source = 'scheduled', this.name = 'Säljaren'})
    : super(Dio());
  final String source;
  String name;
  bool empty = false, allowReserve = true, manyCards = false;
  Object? listFailure, detailFailure, optionsFailure;
  int listReads = 0, choiceReads = 0;
  final listQueries = <Map<String, dynamic>>[], detailCursors = <String?>[];
  final days = <String>[], optionsCursors = <String?>[];
  String? nextCursor, detailCursor, optionsCursor;
  Completer<SellerDirectoryPage>? nextList;
  final optionGates = <String, Completer<SellerDirectoryOptions>>{};

  SellerDirectoryOptions choices(String day) => SellerDirectoryOptions(
    directoryOptionsJson(
      source: source,
      day: day,
      reserve: allowReserve,
      name: name,
      cursor: optionsCursor,
    ),
    directoryTexts,
  );

  @override
  Future<SellerDirectoryPage> sellers({
    SellerDirectoryFilters filters = const SellerDirectoryFilters(),
    String? cursor,
  }) async {
    listReads++;
    listQueries.add({...filters.query, if (cursor != null) 'cursor': cursor});
    if (listFailure != null) throw listFailure!;
    final pending = nextList;
    nextList = null;
    if (pending != null) return pending.future;
    final data = directoryPageJson(
      source: source,
      name: cursor == null ? name : 'Säljare på nästa sida',
      empty: empty,
      cursor: cursor == null ? nextCursor : null,
    );
    if (manyCards && cursor == null && !empty) {
      data['items'] = List.generate(20, (index) {
        final card = directoryCardJson(name: 'Säljare $index');
        card['seller_ref'] = 'seller-$index';
        card['profile_user_id'] = 'subject-$index';
        (card['next'] as Map)['seller_id'] = 'subject-$index';
        for (final service in card['services'] as List) {
          (service['next'] as Map)['seller_id'] = 'subject-$index';
        }
        return card;
      });
    }
    return SellerDirectoryPage(data, directoryTexts);
  }

  @override
  Future<SellerDirectoryDetail> seller(
    String sellerRef, {
    SellerDirectoryFilters filters = const SellerDirectoryFilters(),
    String? cursor,
  }) async {
    detailCursors.add(cursor);
    if (detailFailure != null) throw detailFailure!;
    return SellerDirectoryDetail(
      directoryDetailJson(
        source: source,
        name: name,
        cursor: cursor == null ? detailCursor : null,
      ),
      directoryTexts,
    );
  }

  @override
  Future<SellerDirectoryOptions> options(
    String sellerRef,
    String sessionRef, {
    required String day,
    required String profileUserId,
    SellerDirectoryFilters filters = const SellerDirectoryFilters(),
    String? cursor,
  }) async {
    days.add(day);
    optionsCursors.add(cursor);
    if (optionsFailure != null) throw optionsFailure!;
    final gate = optionGates.remove(day);
    if (gate != null) return gate.future;
    return choices(day);
  }

  @override
  Future<SellerDirectoryBootstrap> bootstrap() async =>
      const SellerDirectoryBootstrap([], directoryTexts);
  @override
  Future<SellerListingChoice> listingChoice() async {
    choiceReads++;
    throw const SellerDirectoryRefusal(
      'disabled_surface',
      'Uppgiften är inte tillgänglig.',
      410,
      directoryTexts,
    );
  }
}

Widget directoryApp(Widget child) => MaterialApp(
  locale: const Locale('sv', 'SE'),
  supportedLocales: const [Locale('sv', 'SE')],
  localizationsDelegates: GlobalMaterialLocalizations.delegates,
  home: Scaffold(body: child),
);

Future<void> directoryReveal(WidgetTester tester, Finder finder) async {
  if (finder.evaluate().isEmpty) {
    final directoryScroll = find.descendant(
      of: find.byKey(const Key('seller-directory')),
      matching: find.byType(Scrollable),
    );
    await tester.scrollUntilVisible(
      finder,
      180,
      scrollable: directoryScroll.first,
    );
  }
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
}

Future<void> directoryClick(WidgetTester tester, Finder finder) async {
  await directoryReveal(tester, finder);
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

Future<void> mountDirectory(
  WidgetTester tester,
  DirectoryFake repo, {
  Future<void> Function(SellerDirectoryOption, String)? reserve,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        sellerDirectoryRepositoryProvider.overrideWithValue(repo),
        profileWindowAvailableProvider.overrideWithValue(false),
      ],
      child: directoryApp(
        SellerDirectory(onReserve: reserve ?? (_, _) async {}),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

class _EntryCompany extends TeacherSessionRepository {
  _EntryCompany() : super(Dio());
  int companyReads = 0, retiredReads = 0;
  @override
  Future<Map<String, dynamic>> companyCalendar() async {
    companyReads++;
    return {'visible': true, 'can_manage': false, 'bookings': []};
  }

  @override
  Future<TeacherSessionPage<OpenSlot>> openSlots() async {
    retiredReads++;
    throw StateError('retired route');
  }
}

void main() {
  test(
    'The entry request uses the catalog and preserves the company route without a legacy GET',
    () async {
      final catalog = DirectoryFake()
        ..listFailure = const SellerDirectoryRefusal(
          'not_lit',
          'Uppgiften är inte tillgänglig.',
          410,
          directoryTexts,
        );
      final company = _EntryCompany();
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.authenticated(
              userId: 'member',
              generation: 1,
            ),
          ),
          sellerDirectoryRepositoryProvider.overrideWithValue(catalog),
          teacherSessionRepositoryProvider.overrideWithValue(company),
        ],
      );
      addTearDown(container.dispose);
      expect(await container.read(bookingEntryOpenProvider.future), isTrue);
      expect(catalog.listReads, 1);
      expect(company.companyReads, 1);
      expect(company.retiredReads, 0);
    },
  );

  test(
    'A late entry refusal for the previous account cannot trigger a company lookup',
    () async {
      final late = Completer<SellerDirectoryPage>();
      final first = DirectoryFake()..nextList = late;
      final second = DirectoryFake();
      final company = _EntryCompany();
      final account = StateProvider<String>((ref) => 'first');
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWith(
            (ref) => AuthSessionScope.authenticated(
              userId: ref.watch(account),
              generation: 1,
            ),
          ),
          sellerDirectoryRepositoryProvider.overrideWith(
            (ref) => ref.watch(account) == 'first' ? first : second,
          ),
          teacherSessionRepositoryProvider.overrideWithValue(company),
        ],
      );
      addTearDown(container.dispose);
      final oldRead = container.read(bookingEntryOpenProvider.future);
      container.read(account.notifier).state = 'second';
      expect(await container.read(bookingEntryOpenProvider.future), isTrue);
      late.completeError(
        const SellerDirectoryRefusal(
          'membership_required',
          'Du behöver ett aktivt medlemskap.',
          403,
          directoryTexts,
        ),
      );
      expect(await oldRead, isTrue);
      await Future<void>.delayed(Duration.zero);
      expect(first.listReads, 1);
      expect(second.listReads, 1);
      expect(company.companyReads, 0);
      expect(company.retiredReads, 0);
    },
  );

  test(
    'The transport sends all filters and the cursor for scoped reads',
    () async {
      final requests = <RequestOptions>[];
      final dio = Dio()
        ..interceptors.add(
          InterceptorsWrapper(
            onRequest: (request, handler) {
              requests.add(request);
              final data = request.path.endsWith('/options')
                  ? directoryOptionsJson()
                  : request.path == ApiPaths.sellerDirectory
                  ? directoryPageJson(cursor: 'bound-cursor')
                  : directoryDetailJson();
              handler.resolve(
                Response(
                  requestOptions: request,
                  statusCode: 200,
                  data: directoryEnvelope(data),
                ),
              );
            },
          ),
        );
      final repo = SellerDirectoryRepository(dio);
      const filters = SellerDirectoryFilters(
        familyRef: 'family',
        maxPriceSek: 950,
        durationMinutes: 45,
        fromDate: '2026-12-02',
        toDate: '2026-12-20',
        channel: 'phone',
      );
      final page = await repo.sellers(filters: filters, cursor: 'bound-cursor');
      expect(page.items.single.profileUserId, 'profile-subject');
      expect(page.bounds.today, DateTime.utc(2026, 12, 1));
      expect(requests.last.queryParameters, {
        ...filters.query,
        'cursor': 'bound-cursor',
      });
      final detail = await repo.seller(
        'opaque-seller',
        filters: filters,
        cursor: 'detail-page',
      );
      expect(detail.sellerKind, 'private_person');
      expect(requests.last.path, '/marketplace/sellers/opaque-seller');
      expect(requests.last.queryParameters['cursor'], 'detail-page');
      final options = await repo.options(
        'opaque-seller',
        'service',
        day: '2026-12-02',
        profileUserId: 'profile-subject',
        filters: filters,
        cursor: 'day-page',
      );
      expect(options.items.last.scheduledOption.revisionId, 'long');
      expect(
        options.items.last.startsAt.toIso8601String(),
        '2026-12-02T09:15:00.000Z',
      );
      expect(
        requests.last.path,
        '/marketplace/sellers/opaque-seller/sessions/service/options',
      );
      expect(requests.last.queryParameters, {
        ...filters.query,
        'day': '2026-12-02',
        'cursor': 'day-page',
      });
      expect(
        requests.every((r) => r.method == 'GET' && r.data == null),
        isTrue,
      );
    },
  );

  test(
    'Mismatched person, service, day, slot ID or page size prevents rendering',
    () async {
      for (final mutate in <void Function(Map<String, dynamic>)>[
        (d) => d['seller_ref'] = 'another',
        (d) => d['session_ref'] = 'another',
        (d) => d['selected_day'] = '2026-12-03',
        (d) => (d['options'] as List).first['seller_id'] = 'another',
        (d) => (d['options'] as List).first['window_id'] = null,
        (d) => d['options'] = List.generate(21, (_) => directoryOptionJson()),
      ]) {
        final dio = Dio()
          ..interceptors.add(
            InterceptorsWrapper(
              onRequest: (r, h) {
                final data = directoryOptionsJson();
                mutate(data);
                h.resolve(
                  Response(
                    requestOptions: r,
                    statusCode: 200,
                    data: directoryEnvelope(data),
                  ),
                );
              },
            ),
          );
        await expectLater(
          SellerDirectoryRepository(dio).options(
            'opaque-seller',
            'service',
            day: '2026-12-02',
            profileUserId: 'profile-subject',
          ),
          throwsFormatException,
        );
      }
      expect(() => sellerDirectoryDay('2026-02-31'), throwsFormatException);
      expect(
        () => SellerDirectoryPage({
          ...directoryPageJson(),
          'items': List.generate(21, (_) => directoryCardJson()),
        }, directoryTexts),
        throwsFormatException,
      );
    },
  );

  test(
    'The 410 and 404 responses preserve Swedish server text and hide internal errors',
    () async {
      for (final status in [410, 404]) {
        final dio = Dio()
          ..interceptors.add(
            InterceptorsWrapper(
              onRequest: (r, h) {
                h.reject(
                  DioException(
                    requestOptions: r,
                    response: Response(
                      requestOptions: r,
                      statusCode: status,
                      data: {
                        ...directoryEnvelope({}),
                        'detail': {
                          'code': 'not_available',
                          'message': 'Uppgiften är inte tillgänglig.',
                        },
                      },
                    ),
                  ),
                );
              },
            ),
          );
        await expectLater(
          SellerDirectoryRepository(dio).sellers(),
          throwsA(
            isA<SellerDirectoryRefusal>()
                .having(
                  (e) => e.message,
                  'message',
                  'Uppgiften är inte tillgänglig.',
                )
                .having(
                  (e) => e.texts['marketplace.retry'],
                  'retry',
                  'Försök igen',
                ),
          ),
        );
      }
    },
  );

  testWidgets(
    'The profile gesture is separate and the next slot loads before explicit booking',
    (t) async {
      final repo = DirectoryFake();
      final reserved = <SellerDirectoryOption>[];
      await mountDirectory(
        t,
        repo,
        reserve: (option, id) async {
          reserved.add(option);
        },
      );
      final trigger = t.widget<ProfileWindowTrigger>(
        find.byType(ProfileWindowTrigger),
      );
      expect(trigger.userId, 'profile-subject');
      await directoryClick(t, find.byType(AppAvatar));
      expect(repo.detailCursors, isEmpty);
      expect(repo.days, isEmpty);
      expect(reserved, isEmpty);
      await directoryClick(
        t,
        find.byKey(const Key('directory-next-opaque-seller')),
      );
      expect(repo.days, ['2026-12-02']);
      expect(reserved, isEmpty);
      expect(find.textContaining('10:15–11:45'), findsOneWidget);
      final longer = repo.choices('2026-12-02').items.last;
      await directoryClick(
        t,
        find.byKey(ValueKey('directory-reserve-${longer.selectionKey}')),
      );
      expect(reserved.single.revisionId, 'long');
      expect(reserved.single.windowId, 'window');
      expect(reserved.single.priceOre, 90000);
    },
  );

  testWidgets(
    'The detail page paginates services and disclosures without merging pages locally',
    (t) async {
      final repo = DirectoryFake()
        ..nextCursor = 'list-2'
        ..detailCursor = 'services-2';
      await mountDirectory(t, repo);
      await directoryClick(
        t,
        find.byKey(const Key('directory-services-opaque-seller')),
      );
      expect(find.text('Privatperson'), findsOneWidget);
      expect(
        find.byKey(const Key('directory-service-service')),
        findsOneWidget,
      );
      await directoryClick(t, find.byKey(const Key('directory-more')));
      expect(repo.detailCursors, [null, 'services-2']);
      await directoryClick(t, find.byKey(const Key('directory-back')));
      await directoryClick(t, find.byKey(const Key('directory-more')));
      expect(repo.listQueries.last['cursor'], 'list-2');
      expect(find.text('Säljare på nästa sida'), findsOneWidget);
      expect(find.text('Säljaren'), findsNothing);
      await directoryClick(t, find.text('Filtrera'));
      await t.enterText(find.byKey(const Key('directory-price')), '750');
      await directoryClick(t, find.byKey(const Key('directory-apply')));
      expect(repo.listQueries.last, {'max_price_sek': 750});
      await directoryClick(t, find.text('Filtrera'));
      await directoryClick(t, find.byKey(const Key('directory-reset')));
      expect(repo.listQueries.last, isEmpty);
    },
  );

  testWidgets(
    'Pagination returns to the first visible card after scrolling through twenty sellers',
    (t) async {
      final repo = DirectoryFake()
        ..manyCards = true
        ..nextCursor = 'list-2';
      await mountDirectory(t, repo);
      await directoryClick(t, find.byKey(const Key('directory-more')));
      expect(repo.listQueries.last['cursor'], 'list-2');
      expect(find.text('Säljare på nästa sida').hitTestable(), findsOneWidget);
      final scroll = t.state<ScrollableState>(
        find
            .descendant(
              of: find.byKey(const Key('seller-directory')),
              matching: find.byType(Scrollable),
            )
            .first,
      );
      expect(scroll.position.pixels, 0);
      expect(find.text('Säljare 19'), findsNothing);
    },
  );

  testWidgets('A stale filter response cannot restore names or time slots', (
    t,
  ) async {
    final repo = DirectoryFake();
    await mountDirectory(t, repo);
    final late = Completer<SellerDirectoryPage>();
    repo.nextList = late;
    await directoryClick(t, find.text('Filtrera'));
    await t.enterText(find.byKey(const Key('directory-price')), '500');
    await t.tap(find.byKey(const Key('directory-apply')));
    await t.pump();
    expect(find.byType(AppAvatar), findsNothing);
    repo.name = 'Aktuellt val';
    await t.tap(find.text('Filtrera'));
    await t.pump();
    await t.pump(const Duration(milliseconds: 300));
    await t.enterText(find.byKey(const Key('directory-price')), '900');
    await t.ensureVisible(find.byKey(const Key('directory-apply')));
    await t.pump();
    await t.tap(find.byKey(const Key('directory-apply')));
    await t.pumpAndSettle();
    late.complete(
      SellerDirectoryPage(
        directoryPageJson(name: 'Föråldrad säljare'),
        directoryTexts,
      ),
    );
    await t.pumpAndSettle();
    expect(find.text('Aktuellt val'), findsOneWidget);
    expect(find.text('Föråldrad säljare'), findsNothing);
    expect(repo.listQueries.last, {'max_price_sek': 900});
  });

  testWidgets(
    'A missing detail removes the photo and name without falling back to an old record',
    (t) async {
      final repo = DirectoryFake()
        ..detailFailure = const SellerDirectoryRefusal(
          'not_available',
          'Uppgiften är inte tillgänglig.',
          404,
          directoryTexts,
        );
      await mountDirectory(t, repo);
      await directoryClick(
        t,
        find.byKey(const Key('directory-services-opaque-seller')),
      );
      expect(find.text('Säljaren'), findsNothing);
      expect(find.byType(AppAvatar), findsNothing);
      expect(find.text('Uppgiften är inte tillgänglig.'), findsOneWidget);
      expect(
        find.text('Inga lediga sessioner matchar ditt val.'),
        findsNothing,
      );
    },
  );

  testWidgets(
    'Switching accounts ignores late reads and resets the list cursor',
    (t) async {
      final first = DirectoryFake();
      final second = DirectoryFake(name: 'Nästa konto');
      final active = StateProvider<SellerDirectoryRepository>((ref) => first);
      final container = ProviderContainer(
        overrides: [
          sellerDirectoryRepositoryProvider.overrideWith(
            (ref) => ref.watch(active),
          ),
          profileWindowAvailableProvider.overrideWithValue(false),
        ],
      );
      addTearDown(container.dispose);
      await t.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: directoryApp(SellerDirectory(onReserve: (_, _) async {})),
        ),
      );
      await t.pumpAndSettle();
      final late = Completer<SellerDirectoryOptions>();
      first.optionGates['2026-12-02'] = late;
      await t.ensureVisible(
        find.byKey(const Key('directory-next-opaque-seller')),
      );
      await t.tap(find.byKey(const Key('directory-next-opaque-seller')));
      await t.pump();
      container.read(active.notifier).state = second;
      await t.pumpAndSettle();
      late.complete(first.choices('2026-12-02'));
      await t.pumpAndSettle();
      expect(find.text('Nästa konto'), findsOneWidget);
      expect(find.byKey(const Key('directory-choose-day')), findsNothing);
      expect(second.listQueries.single, isEmpty);
    },
  );

  testWidgets(
    'Day selection follows the server calendar boundary and hides stale slots on failure',
    (t) async {
      final repo = DirectoryFake();
      await mountDirectory(t, repo);
      await directoryClick(
        t,
        find.byKey(const Key('directory-next-opaque-seller')),
      );
      await directoryClick(t, find.byKey(const Key('directory-choose-day')));
      final picker = t.widget<DatePickerDialog>(find.byType(DatePickerDialog));
      expect(
        [picker.firstDate.year, picker.firstDate.month, picker.firstDate.day],
        [2026, 12, 1],
      );
      expect(
        [picker.lastDate.year, picker.lastDate.month, picker.lastDate.day],
        [2026, 12, 31],
      );
      await directoryClick(t, find.text('31'));
      await directoryClick(t, find.text('OK'));
      expect(repo.days.last, '2026-12-31');
      expect(
        t
            .widget<IconButton>(find.byKey(const Key('directory-next-day')))
            .onPressed,
        isNull,
      );
      repo.optionsFailure = StateError('sensitive technical details');
      await directoryClick(t, find.byKey(const Key('directory-previous-day')));
      expect(find.byKey(const Key('directory-choose-day')), findsNothing);
      expect(find.textContaining('10:15'), findsNothing);
      expect(find.textContaining('sensitive'), findsNothing);
      expect(
        find.text('Uppgifterna kunde inte hämtas. Försök igen.'),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'A reservation retry preserves the command for an identical selection',
    (t) async {
      final repo = DirectoryFake();
      final ids = <String>[];
      await mountDirectory(
        t,
        repo,
        reserve: (option, id) async {
          ids.add(id);
          throw StateError('network');
        },
      );
      await directoryClick(
        t,
        find.byKey(const Key('directory-next-opaque-seller')),
      );
      final options = repo.choices('2026-12-02').items;
      for (final option in [options.first, options.first, options.last]) {
        await directoryClick(
          t,
          find.byKey(ValueKey('directory-reserve-${option.selectionKey}')),
        );
      }
      expect(ids[0], ids[1]);
      expect(ids[2], isNot(ids[0]));
    },
  );

  testWidgets('Disabled actions and empty results produce no reservation button', (
    t,
  ) async {
    final repo = DirectoryFake()..allowReserve = false;
    await mountDirectory(t, repo);
    await directoryClick(
      t,
      find.byKey(const Key('directory-next-opaque-seller')),
    );
    expect(find.text('Reservera'), findsNothing);
    await directoryClick(t, find.byKey(const Key('directory-next-day')));
    expect(find.byKey(const Key('directory-empty')), findsOneWidget);
    expect(find.text('Reservera'), findsNothing);
  });

  testWidgets(
    'Reentry preserves the chosen day and hides stale booking buttons while rechecking',
    (t) async {
      final repo = DirectoryFake();
      await t.pumpWidget(
        ProviderScope(
          overrides: [
            sellerDirectoryRepositoryProvider.overrideWithValue(repo),
            profileWindowAvailableProvider.overrideWithValue(false),
          ],
          child: directoryApp(
            DefaultTabController(
              length: 2,
              child: Column(
                children: [
                  const TabBar(
                    tabs: [
                      Tab(text: 'Boka'),
                      Tab(text: 'Historik'),
                    ],
                  ),
                  Expanded(
                    child: TabBarView(
                      children: [
                        SellerDirectory(
                          tabIndex: 0,
                          onReserve: (_, _) async {},
                        ),
                        const Text('Din historik'),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      await directoryClick(
        t,
        find.byKey(const Key('directory-next-opaque-seller')),
      );
      expect(repo.days, ['2026-12-02']);
      await directoryClick(t, find.text('Historik'));
      final pending = Completer<SellerDirectoryOptions>();
      repo.optionGates['2026-12-02'] = pending;
      await t.tap(find.text('Boka'));
      await t.pump();
      await t.pump(const Duration(milliseconds: 350));
      expect(repo.days, ['2026-12-02', '2026-12-02']);
      expect(find.text('Reservera'), findsNothing);
      expect(find.text('Vägledning'), findsNothing);
      pending.completeError(
        const SellerDirectoryRefusal(
          'not_available',
          'Säljaren eller sessionen är inte tillgänglig.',
          404,
          directoryTexts,
        ),
      );
      await t.pumpAndSettle();
      expect(
        find.text('Säljaren eller sessionen är inte tillgänglig.'),
        findsOneWidget,
      );
      expect(find.text('Reservera'), findsNothing);
      expect(find.byType(AppAvatar), findsNothing);
    },
  );

  testWidgets(
    'A refusal after a tab change refreshes data and preserves the uncertain reservation command',
    (t) async {
      final repo = DirectoryFake();
      final pending = Completer<void>();
      final commands = <String>[];
      await t.pumpWidget(
        ProviderScope(
          overrides: [
            sellerDirectoryRepositoryProvider.overrideWithValue(repo),
            profileWindowAvailableProvider.overrideWithValue(false),
          ],
          child: directoryApp(
            DefaultTabController(
              length: 2,
              child: Column(
                children: [
                  const TabBar(
                    tabs: [
                      Tab(text: 'Boka'),
                      Tab(text: 'Historik'),
                    ],
                  ),
                  Expanded(
                    child: TabBarView(
                      children: [
                        SellerDirectory(
                          tabIndex: 0,
                          onReserve: (_, id) async {
                            commands.add(id);
                            if (commands.length == 1) await pending.future;
                          },
                        ),
                        const Text('Din historik'),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      await directoryClick(
        t,
        find.byKey(const Key('directory-next-opaque-seller')),
      );
      final option = repo.choices('2026-12-02').items.first;
      final reserve = find.byKey(
        ValueKey('directory-reserve-${option.selectionKey}'),
      );
      await directoryClick(t, reserve);
      await directoryClick(t, find.text('Historik'));
      await directoryClick(t, find.text('Boka'));
      expect(find.text('Reservera'), findsNothing);
      expect(repo.days, ['2026-12-02']);
      pending.completeError(StateError('uncertain network result'));
      await t.pumpAndSettle();
      expect(
        find.text('Uppgifterna kunde inte hämtas. Försök igen.'),
        findsOneWidget,
      );
      expect(find.text('Försök igen'), findsOneWidget);
      expect(commands, hasLength(1));
      await directoryClick(t, find.text('Försök igen'));
      expect(repo.days, ['2026-12-02', '2026-12-02']);
      expect(commands, hasLength(1));
      await directoryClick(t, reserve);
      expect(commands, hasLength(2));
      expect(commands[1], commands[0]);
    },
  );

  testWidgets(
    'Mobile and keyboard navigation keep controls distinct',
    (t) async {
      t.view.physicalSize = const Size(390, 844);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);
      final semantics = t.ensureSemantics();
      try {
        await mountDirectory(
          t,
          DirectoryFake(name: 'Säljare med ett längre visningsnamn'),
        );
        expect(
          find
              .byKey(const Key('directory-services-opaque-seller'))
              .hitTestable(),
          findsOneWidget,
        );
        expect(
          find.byKey(const Key('directory-price'), skipOffstage: false),
          findsNothing,
        );
        await directoryClick(t, find.text('Filtrera'));
        await t.enterText(find.byKey(const Key('directory-price')), '750');
        await directoryClick(t, find.text('Filtrera'));
        expect(
          find.byKey(const Key('directory-price'), skipOffstage: false),
          findsNothing,
        );
        await directoryClick(t, find.text('Filtrera'));
        expect(
          t
              .widget<TextFormField>(find.byKey(const Key('directory-price')))
              .controller!
              .text,
          '750',
        );
        await directoryClick(t, find.text('Filtrera'));
        await t.ensureVisible(
          find.byKey(const Key('directory-services-opaque-seller')),
        );
        final button = find.byKey(
          const Key('directory-services-opaque-seller'),
        );
        Focus.of(
          t.element(
            find.descendant(of: button, matching: find.byType(Text)).first,
          ),
        ).requestFocus();
        await t.pump();
        await t.sendKeyEvent(LogicalKeyboardKey.enter);
        await t.pumpAndSettle();
        expect(
          find.byKey(const Key('directory-service-service')),
          findsOneWidget,
        );
        expect(t.takeException(), isNull);
      } finally {
        semantics.dispose();
      }
    },
  );
}
