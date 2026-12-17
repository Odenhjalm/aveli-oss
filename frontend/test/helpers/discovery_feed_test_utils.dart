import 'package:aveli/features/offers/data/education_offer_facts.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/offers/data/special_offer_price_quote.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';

DiscoveryFeed discoveryFeedForCourses(
  DiscoveryFeedSurface surface,
  List<CourseSummary> courses, {
  String candidateSetHash = 'test-candidate-set',
}) {
  return discoveryFeedForItems(surface, [
    for (var index = 0; index < courses.length; index += 1)
      discoveryCourseItem(
        surface,
        courses[index],
        position: index,
        candidateSetHash: candidateSetHash,
      ),
  ], candidateSetHash: candidateSetHash);
}

DiscoveryFeed discoveryFeedForItems(
  DiscoveryFeedSurface surface,
  List<DiscoveryItem> items, {
  String candidateSetHash = 'test-candidate-set',
}) {
  return DiscoveryFeed(
    surface: surface.backendValue,
    items: List<DiscoveryItem>.unmodifiable(items),
    metadata: DiscoveryFeedMetadata(
      surface: surface.backendValue,
      itemCount: items.length,
      courseCount: items.whereType<DiscoveryCourseItem>().length,
      specialOfferCount: items.whereType<DiscoverySpecialOfferItem>().length,
      algorithmVersion: 'typed_discovery_test_v1',
      densityPolicyVersion: 'typed_discovery_test_v1',
      candidateSetHash: candidateSetHash,
    ),
  );
}

DiscoveryCourseItem discoveryCourseItem(
  DiscoveryFeedSurface surface,
  CourseSummary course, {
  required int position,
  String candidateSetHash = 'test-candidate-set',
}) {
  return DiscoveryCourseItem(
    course: course,
    cta: const DiscoveryCtaData(
      type: 'view_course',
      textId: 'discovery.course.cta.view',
      enabled: true,
      action: null,
      reasonCode: null,
    ),
    access: const DiscoveryAccessData(
      state: 'course_available',
      reasonCode: null,
    ),
    itemPlacement: discoveryPlacement(
      surface,
      position: position,
      itemType: 'course',
      itemKey: 'course:${course.id}',
      candidateSetHash: candidateSetHash,
    ),
  );
}

DiscoverySpecialOfferItem discoverySpecialOfferItem(
  DiscoveryFeedSurface surface, {
  String id = 'offer-1',
  String productTitle = 'Änglautbildning',
  String? productTagline = 'Kurerat utbildningspaket',
  String packageDescription =
      'En samlad paketresa med backendstyrd beskrivning.',
  String? formattedPrice = '490.00 kr',
  SpecialOfferPriceQuote? priceQuote,
  EducationOfferFacts? educationFacts,
  SpecialOfferValueSummaryData? valueSummary,
  int includedCourseCount = 3,
  String teacherId = 'teacher-1',
  String? teacherName = 'Aveli Teacher',
  String? imageUrl = 'https://assets.test/special-offer.jpg',
  bool readyForDiscovery = true,
  bool checkoutReady = true,
  bool checkoutAvailable = false,
  DiscoveryCtaData cta = const DiscoveryCtaData(
    type: 'view_package',
    textId: 'discovery.special_offer.cta.view_package',
    enabled: true,
    action: <String, Object?>{'type': 'special_offer_package'},
    reasonCode: null,
  ),
  required int position,
  String candidateSetHash = 'test-candidate-set',
}) {
  return DiscoverySpecialOfferItem(
    id: id,
    productTitle: productTitle,
    productTagline: productTagline,
    packageDescription: packageDescription,
    formattedPrice: formattedPrice,
    priceQuote: priceQuote,
    educationFacts: educationFacts,
    valueSummary: valueSummary,
    teacher: DiscoveryTeacherSummary(
      teacherId: teacherId,
      displayName: teacherName,
    ),
    image: imageUrl == null
        ? null
        : DiscoverySpecialOfferImage(
            mediaId: 'media-$id',
            state: 'ready',
            resolvedUrl: imageUrl,
            compositorVersion: 'landscape_luxury_hybrid_v1',
            outputWidth: 1600,
            outputHeight: 1000,
            aspectRatio: 1.6,
          ),
    includedCourseCount: includedCourseCount,
    includedCourses: [
      for (var index = 0; index < includedCourseCount; index += 1)
        DiscoveryIncludedCoursePreview(
          courseId: 'course-${index + 1}',
          slug: 'course-${index + 1}',
          title: 'Course ${index + 1}',
          description: 'Course ${index + 1} public description.',
          position: index + 1,
          groupPosition: index + 1,
          lessonCount: switch (index) {
            0 => 5,
            1 => 4,
            2 => 3,
            _ => index + 1,
          },
          exerciseCount: switch (index) {
            0 => 2,
            1 => 2,
            2 => 1,
            _ => 1,
          },
          coverMediaId: 'cover-${index + 1}',
          cover: const CourseCoverData(
            mediaId: 'cover',
            state: 'ready',
            resolvedUrl: 'https://assets.test/cover.jpg',
          ),
        ),
    ],
    readiness: DiscoverySpecialOfferReadiness(
      lifecycleStatus: 'active',
      productTitleReady: true,
      productDescriptionReady: true,
      productSurfaceReadyForDiscovery: true,
      imageCurrent: readyForDiscovery,
      imageBlockedReason: null,
      prepared: true,
      sellable: true,
      checkoutReady: checkoutReady,
      checkoutAvailable: checkoutAvailable,
      commerceStatus: null,
      blockedReason: readyForDiscovery ? null : 'not_ready',
      readyForDiscovery: readyForDiscovery,
    ),
    checkoutReady: checkoutReady,
    checkoutAvailable: checkoutAvailable,
    cta: cta,
    access: const DiscoveryAccessData(
      state: 'package_preview_available',
      reasonCode: null,
    ),
    itemPlacement: discoveryPlacement(
      surface,
      position: position,
      itemType: 'special_offer',
      itemKey: 'special_offer:$id',
      candidateSetHash: candidateSetHash,
    ),
  );
}

SpecialOfferPackageView specialOfferPackageView({
  String id = 'offer-1',
  String productTitle = 'Änglautbildning',
  bool checkoutAvailable = false,
  SpecialOfferPackageStructureVisibility structureVisibility =
      SpecialOfferPackageStructureVisibility.publicGeneric,
  List<SpecialOfferPackageStructureCourse>? structureCourses,
  int includedLessonCount = 12,
  int includedExerciseCount = 5,
  int? totalDurationSeconds,
  DiscoveryCtaData? cta,
  SpecialOfferPriceQuote? priceQuote,
  EducationOfferFacts? educationFacts,
  SpecialOfferValueSummaryData? valueSummary,
}) {
  final item = discoverySpecialOfferItem(
    DiscoveryFeedSurface.courseCatalog,
    id: id,
    productTitle: productTitle,
    checkoutAvailable: checkoutAvailable,
    priceQuote: priceQuote,
    educationFacts: educationFacts,
    valueSummary: valueSummary,
    cta:
        cta ??
        (checkoutAvailable
            ? const DiscoveryCtaData(
                type: 'buy_package',
                textId: 'special_offer.buy_package',
                enabled: true,
                action: <String, Object?>{
                  'type': 'special_offer_checkout',
                  'label': 'Köp erbjudandet nu',
                },
                reasonCode: null,
              )
            : DiscoveryCtaData(
                type: 'start_journey',
                textId: 'acquisition.start_journey',
                enabled: true,
                action: <String, Object?>{
                  'type': 'create_acquisition_intent',
                  'special_offer_id': id,
                  'destination_path': '/offers/$id',
                  'label': 'Starta din resa – inklusive 30 dagars medlemskap',
                },
                reasonCode: null,
              )),
    position: 0,
  );
  return SpecialOfferPackageView(
    item: item,
    metadata: const SpecialOfferPackageViewMetadata(
      projectionVersion: 'special_offer_package_view_test_v1',
      projectionHash: 'package-view-hash',
    ),
    structureVisibility: structureVisibility,
    courses:
        structureCourses ??
        specialOfferPackageStructureCourses(visibility: structureVisibility),
    includedLessonCount: includedLessonCount,
    includedExerciseCount: includedExerciseCount,
    totalDurationSeconds: totalDurationSeconds,
  );
}

List<SpecialOfferPackageStructureCourse> specialOfferPackageStructureCourses({
  SpecialOfferPackageStructureVisibility visibility =
      SpecialOfferPackageStructureVisibility.publicGeneric,
}) {
  final named =
      visibility == SpecialOfferPackageStructureVisibility.memberNamed ||
      visibility == SpecialOfferPackageStructureVisibility.publicNamed;
  return [
    SpecialOfferPackageStructureCourse(
      coursePosition: 1,
      courseTitle: 'Course 1',
      lessons: [
        SpecialOfferPackageStructureLesson(
          position: 1,
          label: named ? 'Introduktion' : 'Lektion 1',
          previewDescription: named
              ? 'Öva på att planera en kort workshop. '
                    'Välj en fråga att diskutera i par och en övning för hela gruppen. '
                    'Avsätt fem minuter för att sammanfatta vad deltagarna kom fram till.'
              : null,
          exercises: [
            SpecialOfferPackageStructureExercise(
              position: 1,
              label: named ? 'Beskyddscirkel' : 'Övning 1',
            ),
            SpecialOfferPackageStructureExercise(
              position: 2,
              label: named ? 'Reflektionsövning' : 'Övning 2',
            ),
          ],
        ),
        SpecialOfferPackageStructureLesson(
          position: 2,
          label: named ? 'Skyddscirkeln' : 'Lektion 2',
          previewDescription: named
              ? 'I den här lektionen utforskar du skyddscirkeln som en symbolisk '
                    'ram för din praktik. Du får bekanta dig med visualisering '
                    'och reflektera över hur tydliga gränser kan stödja ditt fokus.'
              : null,
          exercises: const [],
        ),
      ],
    ),
    SpecialOfferPackageStructureCourse(
      coursePosition: 2,
      courseTitle: 'Course 2',
      lessons: [
        SpecialOfferPackageStructureLesson(
          position: 1,
          label: named ? 'Ritual 1' : 'Lektion 1',
          exercises: const [],
        ),
      ],
    ),
  ];
}

DiscoveryPlacementData discoveryPlacement(
  DiscoveryFeedSurface surface, {
  required int position,
  required String itemType,
  required String itemKey,
  String candidateSetHash = 'test-candidate-set',
}) {
  return DiscoveryPlacementData(
    surface: surface.backendValue,
    position: position,
    itemKey: itemKey,
    itemType: itemType,
    algorithmVersion: 'typed_discovery_test_v1',
    densityPolicyVersion: 'typed_discovery_test_v1',
    candidateSetHash: candidateSetHash,
  );
}
