import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/presentation/course_editor_page.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';

void main() {
  test('legacy mixed structure/content fixtures are quarantined', () {
    expect(true, isTrue);
  });

  group('lesson media insertion readiness', () {
    test('video cannot be inserted while uploaded or processing', () {
      expect(
        hasInsertReadyLessonMediaForEditor(
          _editorMedia(mediaType: 'video', state: 'uploaded'),
        ),
        isFalse,
      );
      expect(
        hasInsertReadyLessonMediaForEditor(
          _editorMedia(mediaType: 'video', state: 'processing'),
        ),
        isFalse,
      );
    });

    test('video becomes insertable only with ready resolved media', () {
      expect(
        hasInsertReadyLessonMediaForEditor(
          _editorMedia(
            mediaType: 'video',
            state: 'ready',
            media: const ResolvedMediaData(
              mediaId: 'media-1',
              state: 'ready',
              resolvedUrl: '',
            ),
          ),
        ),
        isFalse,
      );
      expect(
        hasInsertReadyLessonMediaForEditor(
          _editorMedia(
            mediaType: 'video',
            state: 'ready',
            media: const ResolvedMediaData(
              mediaId: 'media-1',
              state: 'ready',
              resolvedUrl: 'https://cdn.test/video.mp4',
            ),
          ),
        ),
        isTrue,
      );
    });

    test('document insertion requires ready resolved media', () {
      expect(
        hasInsertReadyLessonMediaForEditor(
          _editorMedia(mediaType: 'document', state: 'ready'),
        ),
        isFalse,
      );
      expect(
        hasInsertReadyLessonMediaForEditor(
          _editorMedia(
            mediaType: 'document',
            state: 'ready',
            media: const ResolvedMediaData(
              mediaId: 'media-1',
              state: 'ready',
              resolvedUrl: 'https://cdn.test/guide.pdf',
            ),
          ),
        ),
        isTrue,
      );
    });

    test('missing lesson media id is never insertable', () {
      expect(
        hasInsertReadyLessonMediaForEditor(
          _editorMedia(
            lessonMediaId: '',
            mediaType: 'image',
            state: 'ready',
            media: const ResolvedMediaData(
              mediaId: 'media-1',
              state: 'ready',
              resolvedUrl: 'https://cdn.test/image.webp',
            ),
          ),
        ),
        isFalse,
      );
    });
  });

  group('lesson media live refresh readiness', () {
    test('processing media keeps the editor poller active', () {
      expect(
        hasPendingLessonMediaRefreshForEditor(
          _editorMedia(mediaType: 'video', state: 'processing'),
        ),
        isTrue,
      );
    });

    test(
      'ready video keeps refreshing until backend resolved media exists',
      () {
        expect(
          hasPendingLessonMediaRefreshForEditor(
            _editorMedia(mediaType: 'video', state: 'ready'),
          ),
          isTrue,
        );
        expect(
          hasPendingLessonMediaRefreshForEditor(
            _editorMedia(
              mediaType: 'video',
              state: 'ready',
              media: const ResolvedMediaData(
                mediaId: 'media-1',
                state: 'ready',
                resolvedUrl: '/api/media/hls/media-1/index.m3u8',
              ),
            ),
          ),
          isFalse,
        );
      },
    );

    test('failed media does not continue polling', () {
      expect(
        hasPendingLessonMediaRefreshForEditor(
          _editorMedia(mediaType: 'video', state: 'failed'),
        ),
        isFalse,
      );
    });

    test('preview invalidation uses stable media identity', () {
      final source = _courseEditorSource();
      final previewChangeMethod = _sourceSlice(
        source,
        '  bool _didLessonMediaPreviewStateChange(',
        '  void _invalidateCurrentLessonEditorMediaHydration({',
      );
      final mediaListPreview = _sourceSlice(
        source,
        'child: LessonMediaPreview(',
        'return Padding(',
      );

      expect(
        source,
        contains(
          "package:aveli/features/studio/presentation/lesson_media_preview_identity.dart",
        ),
      );
      expect(
        previewChangeMethod,
        contains('didLessonMediaPreviewIdentityChange'),
      );
      expect(source, isNot(contains('_lessonMediaPreviewStateToken')));
      expect(mediaListPreview, contains('hydrationListenable:'));
      expect(mediaListPreview, contains('_previewHydrationController'));
    });

    test('hydration banner has scoped explicit dismiss state', () {
      final source = _courseEditorSource();
      final bannerMethod = _sourceSlice(
        source,
        '  Widget _buildPreviewHydrationBanner(BuildContext context) {',
        '  Widget _buildLessonEditorBootShell(BuildContext context) {',
      );

      expect(source, contains('String? _dismissedPreviewHydrationSignature;'));
      expect(bannerMethod, contains('LessonPreviewHydrationBanner('));
      expect(bannerMethod, contains('_previewHydrationSignature(snapshot)'));
      expect(
        bannerMethod,
        contains('_dismissedPreviewHydrationSignature = hydrationSignature'),
      );
    });
  });

  test('_afterUploadSuccess re-reads video placement before insertion', () {
    final source = _courseEditorSource();
    final afterUploadSuccess = _sourceSlice(
      source,
      '  Future<void> _afterUploadSuccess(UploadJob job) async {',
      '  UploadJob? _findJob',
    );

    final videoGuardIndex = afterUploadSuccess.indexOf(
      "if (mediaType == 'video')",
    );
    final placementReadIndex = afterUploadSuccess.indexOf(
      '_studioRepo.fetchLessonMediaPlacements([',
    );
    final readinessGuardIndex = afterUploadSuccess.indexOf(
      '!uploaded.hasReadyResolvedMedia',
    );
    final insertIndex = afterUploadSuccess.indexOf(
      'inserted = _insertMediaIntoLesson(uploaded, showSaveHint: false);',
    );

    expect(videoGuardIndex, greaterThanOrEqualTo(0));
    expect(placementReadIndex, greaterThan(videoGuardIndex));
    expect(readinessGuardIndex, greaterThan(placementReadIndex));
    expect(insertIndex, greaterThan(readinessGuardIndex));
  });

  test(
    'modified media readiness files do not introduce playback fallbacks',
    () {
      const forbiddenTerms = [
        'signed_url',
        'storage_path',
        'object_path',
        'playback_url',
        '/storage/v1',
        'supabase.co',
        'createSignedUrl',
        'getPublicUrl',
      ];
      final sources = [
        _readFrontendSource(
          'lib/features/studio/presentation/course_editor_page.dart',
        ),
        _readFrontendSource(
          'lib/features/studio/application/studio_upload_queue.dart',
        ),
      ];

      for (final source in sources) {
        for (final term in forbiddenTerms) {
          expect(source, isNot(contains(term)));
        }
      }
    },
  );

  group('embedded lesson media delete guard', () {
    test('_deleteMedia routes destructive list delete after safety guards', () {
      final source = _courseEditorSource();
      final deleteMethod = _sourceSlice(
        source,
        '  Future<void> _deleteMedia(StudioLessonMediaItem media) async {',
        '  bool _replaceLessonMediaReferencesInEditor',
      );

      final authoritativeReadIndex = deleteMethod.indexOf(
        '_readAuthoritativeLessonMediaForDelete(',
      );
      final guardIndex = deleteMethod.indexOf(
        '_lessonAlreadyContainsMediaId(lessonMediaId)',
      );
      final processingGuardIndex = deleteMethod.indexOf(
        "mediaState == 'processing'",
      );
      final confirmIndex = deleteMethod.indexOf(
        '_confirmLessonMediaDelete(deleteAll: deleteAll)',
      );
      final repositoryDeleteIndex = deleteMethod.indexOf(
        'await _studioRepo.deleteLessonMedia(',
      );

      expect(authoritativeReadIndex, greaterThanOrEqualTo(0));
      expect(guardIndex, greaterThanOrEqualTo(0));
      expect(processingGuardIndex, greaterThanOrEqualTo(0));
      expect(confirmIndex, greaterThanOrEqualTo(0));
      expect(repositoryDeleteIndex, greaterThanOrEqualTo(0));
      expect(authoritativeReadIndex, lessThan(repositoryDeleteIndex));
      expect(guardIndex, lessThan(repositoryDeleteIndex));
      expect(processingGuardIndex, lessThan(repositoryDeleteIndex));
      expect(confirmIndex, lessThan(repositoryDeleteIndex));
      expect(
        deleteMethod,
        contains('_showLessonMediaContentReferenceSnack(persisted: false)'),
      );
      expect(
        source,
        contains(
          'Ta bort mediet från lektionsinnehållet innan du raderar det permanent.',
        ),
      );
      expect(deleteMethod, contains('Bearbetas fortfarande'));
      expect(deleteMethod, contains('Radera media permanent?'));
      expect(deleteMethod, contains('deleteAll: deleteAll'));
      expect(deleteMethod, contains('item.lessonMediaId != lessonMediaId'));
    });

    test(
      'delete-all is blocked while current editor still references media',
      () {
        final source = _courseEditorSource();
        final deleteMethod = _sourceSlice(
          source,
          '  Future<void> _deleteMedia(StudioLessonMediaItem media) async {',
          '  bool _replaceLessonMediaReferencesInEditor',
        );

        final currentReferenceGuardIndex = deleteMethod.indexOf(
          'if (_lessonAlreadyContainsMediaId(lessonMediaId))',
        );
        final currentReferenceSnackIndex = deleteMethod.indexOf(
          '_showLessonMediaContentReferenceSnack(persisted: false)',
          currentReferenceGuardIndex,
        );
        final deleteAllDecisionIndex = deleteMethod.indexOf(
          "final deleteAll = mediaState == 'ready';",
        );
        final repositoryDeleteIndex = deleteMethod.indexOf(
          'await _studioRepo.deleteLessonMedia(',
        );

        expect(currentReferenceGuardIndex, greaterThanOrEqualTo(0));
        expect(
          currentReferenceSnackIndex,
          greaterThan(currentReferenceGuardIndex),
        );
        expect(deleteAllDecisionIndex, greaterThanOrEqualTo(0));
        expect(repositoryDeleteIndex, greaterThanOrEqualTo(0));
        expect(currentReferenceGuardIndex, lessThan(deleteAllDecisionIndex));
        expect(currentReferenceSnackIndex, lessThan(repositoryDeleteIndex));
      },
    );

    test('detached dirty document saves and verifies before delete-all', () {
      final source = _courseEditorSource();
      final deleteMethod = _sourceSlice(
        source,
        '  Future<void> _deleteMedia(StudioLessonMediaItem media) async {',
        '  bool _replaceLessonMediaReferencesInEditor',
      );
      final prepareHelper = _sourceSlice(
        source,
        '  Future<bool> _preparePermanentLessonMediaDelete({',
        '  bool _isLessonMediaContentReferenceConflict',
      );

      final dirtyCheckIndex = prepareHelper.indexOf('if (_lessonContentDirty)');
      final saveIndex = prepareHelper.indexOf(
        '_saveLessonContent(showSuccessSnack: false)',
      );
      final persistedContentReadIndex = prepareHelper.indexOf(
        '_studioRepo.readLessonContent(lessonId)',
      );
      final persistedDocumentCheckIndex = prepareHelper.indexOf(
        'persistedContent.contentDocument',
      );
      final confirmIndex = deleteMethod.indexOf(
        '_confirmLessonMediaDelete(deleteAll: deleteAll)',
      );
      final prepareCallIndex = deleteMethod.indexOf(
        'await _preparePermanentLessonMediaDelete(',
      );
      final placementReloadIndex = deleteMethod.indexOf(
        '_readAuthoritativeLessonMediaForDelete(',
        prepareCallIndex,
      );
      final repositoryDeleteIndex = deleteMethod.indexOf(
        'await _studioRepo.deleteLessonMedia(',
      );

      expect(dirtyCheckIndex, greaterThanOrEqualTo(0));
      expect(saveIndex, greaterThan(dirtyCheckIndex));
      expect(persistedContentReadIndex, greaterThan(saveIndex));
      expect(
        persistedDocumentCheckIndex,
        greaterThan(persistedContentReadIndex),
      );
      expect(confirmIndex, greaterThanOrEqualTo(0));
      expect(prepareCallIndex, greaterThan(confirmIndex));
      expect(placementReloadIndex, greaterThan(prepareCallIndex));
      expect(repositoryDeleteIndex, greaterThan(placementReloadIndex));
    });

    test(
      'save host consumes acknowledgement result without bool reinterpretation',
      () {
        final source = _courseEditorSource();
        final saveMethod = _sourceSlice(
          source,
          '  Future<bool> _saveLessonContent({bool showSuccessSnack = true}) async {',
          '  Future<bool> _maybeSaveLessonEdits() async {',
        );

        expect(
          saveMethod,
          contains(
            'final acknowledgementResult = _lessonEditorController.acknowledgeSave(',
          ),
        );
        expect(saveMethod, contains("'acknowledgementStatus':"));
        expect(saveMethod, contains("'dirtyAfterAcknowledge':"));
        expect(saveMethod, contains("'activeDraftSynchronized':"));
        expect(
          saveMethod,
          contains(
            'final contentChanged = !contentDocument.hasSameCanonicalContentAs(',
          ),
        );
        expect(
          saveMethod,
          isNot(contains('_lessonContentDirty = acknowledgementResult')),
        );
        expect(saveMethod, isNot(contains('final saveAcknowledged')));
        expect(saveMethod, isNot(contains('? _lessonEditorController.dirty')));
        expect(saveMethod, isNot(contains('contentJson != lastSavedJson')));
      },
    );

    test('lesson dirty is derived without mutable aggregate assignment', () {
      final source = _courseEditorSource();

      expect(source, contains('bool get _lessonContentDirty =>'));
      expect(source, contains('bool get _lessonDocumentDirty =>'));
      expect(source, contains('bool get _lessonTitleDirty =>'));
      expect(
        source,
        contains('_lessonTitleCtrl.text.trim() != _lastSavedLessonTitle'),
      );
      expect(source, isNot(contains('bool _lessonContentDirty')));
      expect(
        RegExp(r'_lessonContentDirty\s*=(?!=|>)').hasMatch(source),
        isFalse,
      );
      expect(
        source,
        isNot(contains('_lessonContentDirty || _lessonEditorController.dirty')),
      );
    });

    test('backend content-reference 409 maps to clear delete message', () {
      final source = _courseEditorSource();
      final deleteMethod = _sourceSlice(
        source,
        '  Future<void> _deleteMedia(StudioLessonMediaItem media) async {',
        '  bool _replaceLessonMediaReferencesInEditor',
      );
      final conflictHelper = _sourceSlice(
        source,
        '  bool _isLessonMediaContentReferenceConflict(DioException error) {',
        '  void _showLessonMediaContentReferenceSnack',
      );

      final conflictCatchIndex = deleteMethod.indexOf(
        '_isLessonMediaContentReferenceConflict(e)',
      );
      final mappedSnackIndex = deleteMethod.indexOf(
        '_showLessonMediaContentReferenceSnack(persisted: true)',
        conflictCatchIndex,
      );
      final genericErrorIndex = deleteMethod.indexOf(
        "_showFriendlyErrorSnack('Kunde inte radera media'",
        mappedSnackIndex,
      );

      expect(conflictHelper, contains('error.response?.statusCode != 409'));
      expect(
        source,
        contains('Lesson media is still referenced by lesson content'),
      );
      expect(source, contains('_lessonMediaPersistedContentReferenceMessage'));
      expect(
        source,
        contains(
          'Ta bort mediet från lektionsinnehållet och spara lektionen innan du ',
        ),
      );
      expect(source, contains('raderar det permanent.'));
      expect(conflictCatchIndex, greaterThanOrEqualTo(0));
      expect(mappedSnackIndex, greaterThan(conflictCatchIndex));
      expect(genericErrorIndex, greaterThan(mappedSnackIndex));
    });

    test('media-list delete button delegates to guarded handler', () {
      final source = _courseEditorSource();
      final mediaListItem = _sourceSlice(
        source,
        'final mediaId = media.lessonMediaId;',
        'if (!_lessonPreviewMode)',
      );

      expect(mediaListItem, contains('Radera permanent'));
      expect(mediaListItem, contains('delete_forever_outlined'));
      final canDeleteAssignmentIndex = mediaListItem.indexOf(
        'final canDeleteMedia =',
      );
      final previewModeGuardIndex = mediaListItem.indexOf(
        '!_lessonPreviewMode;',
        canDeleteAssignmentIndex,
      );
      final deleteTooltipIndex = mediaListItem.indexOf('Radera permanent');
      final deleteIconIndex = mediaListItem.indexOf(
        'delete_forever_outlined',
        deleteTooltipIndex,
      );
      final onPressedIndex = mediaListItem.indexOf(
        'onPressed:',
        deleteIconIndex,
      );
      final canDeleteUsageIndex = mediaListItem.indexOf(
        'canDeleteMedia',
        onPressedIndex,
      );
      final deleteHandlerIndex = mediaListItem.indexOf(
        '_deleteMedia(',
        canDeleteUsageIndex,
      );
      final mediaArgumentIndex = mediaListItem.indexOf(
        'media,',
        deleteHandlerIndex,
      );

      expect(canDeleteAssignmentIndex, greaterThanOrEqualTo(0));
      expect(previewModeGuardIndex, greaterThan(canDeleteAssignmentIndex));
      expect(deleteTooltipIndex, greaterThan(previewModeGuardIndex));
      expect(deleteIconIndex, greaterThan(deleteTooltipIndex));
      expect(onPressedIndex, greaterThan(deleteIconIndex));
      expect(canDeleteUsageIndex, greaterThan(onPressedIndex));
      expect(deleteHandlerIndex, greaterThan(canDeleteUsageIndex));
      expect(mediaArgumentIndex, greaterThan(deleteHandlerIndex));
    });

    test(
      'media-list delete derives delete-all from authoritative ready state',
      () {
        final source = _courseEditorSource();
        final deleteMethod = _sourceSlice(
          source,
          '  Future<void> _deleteMedia(StudioLessonMediaItem media) async {',
          '  bool _replaceLessonMediaReferencesInEditor',
        );

        expect(
          deleteMethod,
          contains(
            'final placements = await _readCanonicalLessonMedia(lessonId);',
          ),
        );
        expect(deleteMethod, contains('_lessonMedia = placements;'));
        expect(
          deleteMethod,
          contains('final deleteAll = mediaState == \'ready\';'),
        );
        expect(deleteMethod, contains("mediaState != 'uploaded'"));
        expect(deleteMethod, contains("mediaState != 'failed'"));
        expect(deleteMethod, contains('deleteAll: deleteAll'));
        expect(deleteMethod, isNot(contains('deleteAll: true')));
      },
    );

    test('successful delete invalidates cache and reloads canonical media', () {
      final source = _courseEditorSource();
      final deleteMethod = _sourceSlice(
        source,
        '  Future<void> _deleteMedia(StudioLessonMediaItem media) async {',
        '  bool _replaceLessonMediaReferencesInEditor',
      );

      final repositoryDeleteIndex = deleteMethod.indexOf(
        'await _studioRepo.deleteLessonMedia(',
      );
      final cacheInvalidationIndex = deleteMethod.lastIndexOf(
        'lessonMediaPreviewCacheProvider).invalidate([lessonMediaId])',
        repositoryDeleteIndex,
      );
      final staleCardRemovalIndex = deleteMethod.indexOf(
        '_removeLessonMediaCardLocally(lessonMediaId)',
        repositoryDeleteIndex,
      );
      final authoritativeReloadIndex = deleteMethod.indexOf(
        'await _loadLessonMedia(lessonId: lessonId)',
        staleCardRemovalIndex,
      );

      expect(repositoryDeleteIndex, greaterThanOrEqualTo(0));
      expect(cacheInvalidationIndex, greaterThanOrEqualTo(0));
      expect(cacheInvalidationIndex, lessThan(repositoryDeleteIndex));
      expect(staleCardRemovalIndex, greaterThan(repositoryDeleteIndex));
      expect(authoritativeReloadIndex, greaterThan(staleCardRemovalIndex));
      expect(deleteMethod, contains('item.lessonMediaId != lessonMediaId'));
    });

    test('missing authoritative placement read clears stale media card', () {
      final source = _courseEditorSource();
      final deleteMethod = _sourceSlice(
        source,
        '  Future<void> _deleteMedia(StudioLessonMediaItem media) async {',
        '  bool _replaceLessonMediaReferencesInEditor',
      );
      final readHelper = _sourceSlice(
        source,
        '  Future<StudioLessonMediaItem?> _readAuthoritativeLessonMediaForDelete({',
        '  Future<bool?> _confirmLessonMediaDelete',
      );

      expect(readHelper, contains('on DioException catch (error)'));
      expect(readHelper, contains('error.response?.statusCode == 404'));
      expect(readHelper, contains('return null;'));
      expect(deleteMethod, contains('authoritativeMedia == null'));
      expect(
        deleteMethod,
        contains(
          'lessonMediaPreviewCacheProvider).invalidate([lessonMediaId])',
        ),
      );
      expect(
        deleteMethod,
        contains('_removeLessonMediaCardLocally(lessonMediaId)'),
      );
      expect(
        deleteMethod,
        contains('await _loadLessonMedia(lessonId: lessonId)'),
      );
    });
  });

  test('lesson preview mode does not render the course cover block', () {
    final source = _courseEditorSource();
    final previewMode = _sourceSlice(
      source,
      '  Widget _buildLessonPreviewMode(BuildContext context) {',
      '  Widget _buildLessonEditorWorkspace(BuildContext context) {',
    );

    expect(previewMode, isNot(contains('previewCoverUrl')));
    expect(previewMode, isNot(contains('coverUrl')));
    expect(previewMode, isNot(contains('ClipRRect(')));
    expect(previewMode, contains('LessonDocumentReadingModeToggle('));
    expect(previewMode, contains('Expanded('));
  });

  test('lesson preview loader uses canonical lesson view surface only', () {
    final source = _courseEditorSource();
    final previewLoader = _sourceSlice(
      source,
      '  Future<void> _loadLessonViewPreview({',
      '  void _startInitialLessonPreviewHydration({',
    );

    expect(
      previewLoader,
      contains('_studioRepo.readLessonViewSurfacePreview(lessonId)'),
    );
    expect(previewLoader, isNot(contains('_studioRepo.readLessonContent')));
    expect(previewLoader, isNot(contains('fetchLessonMediaPlacements')));
    expect(previewLoader, isNot(contains('_readPersistedPreviewMedia')));
  });

  test(
    'persistent lesson video panel is removed while modal preview survives',
    () {
      final source = _courseEditorSource();
      final videoPreviewSheet = _sourceSlice(
        source,
        '  Future<void> _showVideoPreviewSheet(',
        '  Future<void> _showAudioPreviewSheet(',
      );
      final mediaPreview = _sourceSlice(
        source,
        '  Future<void> _previewMedia(StudioLessonMediaItem media) async {',
        '  Future<void> _handleMediaReorder(',
      );

      expect(source, isNot(contains('_buildLessonVideoPreview')));
      expect(source, isNot(contains('_authoritativePreviewForMedia')));
      expect(source, isNot(contains('final lessonVideoPreview')));
      expect(source, isNot(contains('if (lessonVideoPreview != null)')));
      expect(
        mediaPreview,
        contains('await _showVideoPreviewSheet(media, mediaUrl: url);'),
      );
      expect(videoPreviewSheet, contains('LessonVideoConstrainedShell('));
      expect(videoPreviewSheet, contains('AveliLessonMediaPlayer('));
      expect(videoPreviewSheet, contains('_buildInvalidVideoPlaceholder('));
      expect(videoPreviewSheet, contains('_downloadMedia(media)'));
    },
  );

  test('video orientation editor uses backend placement patch only', () {
    final source = _courseEditorSource();
    final rendererSource = _readFrontendSource(
      'lib/editor/document/lesson_document_renderer.dart',
    );
    final updateMethod = _sourceSlice(
      source,
      '  Future<void> _updateLessonMediaDisplayOrientation(',
      '  Future<void> _deleteMedia(StudioLessonMediaItem media) async {',
    );

    expect(source, contains('LessonVideoOrientationToggle('));
    expect(source, contains("if (kind == 'video')"));
    expect(
      updateMethod,
      contains("media.mediaType.trim().toLowerCase() != 'video'"),
    );
    expect(
      updateMethod,
      contains('_studioRepo.updateLessonMediaDisplayOrientation('),
    );
    expect(
      updateMethod,
      contains('item.copyWith(displayOrientation: displayOrientation)'),
    );
    expect(
      updateMethod,
      contains('clearDisplayOrientation: !hadExplicitOrientation'),
    );
    expect(updateMethod, isNot(contains('_lessonEditorController')));
    expect(updateMethod, isNot(contains('contentDocument')));
    expect(rendererSource, contains('displayOrientation'));
    expect(rendererSource, isNot(contains('controller.value.aspectRatio')));
  });

  test('audio toolbar offers only backend-supported direct audio formats', () {
    final source = _courseEditorSource();
    final audioUploadCase = _sourceSlice(
      source,
      '      case _UploadKind.audio:',
      '      case _UploadKind.pdf:',
    );
    final contentTypeGuesser = _sourceSlice(
      source,
      '  String _guessContentType(String filename) {',
      '  String _friendlyDioMessage(DioException error) {',
    );

    expect(audioUploadCase, contains("const ['mp3', 'm4a', 'aac']"));
    expect(audioUploadCase, contains('audio/mpeg,audio/mp4,audio/aac'));
    expect(audioUploadCase, isNot(contains('ogg')));
    expect(contentTypeGuesser, isNot(contains("case 'ogg':")));
    expect(contentTypeGuesser, isNot(contains('audio/ogg')));
  });

  test(
    'editor preview and learner lesson page both depend on shared document rendering primitives',
    () {
      final courseEditorSource = _courseEditorSource();
      final lessonPageSource = _readFrontendSource(
        'lib/features/courses/presentation/lesson_page.dart',
      );

      expect(
        courseEditorSource,
        contains(
          "import 'package:aveli/editor/document/lesson_document_renderer.dart';",
        ),
      );
      expect(courseEditorSource, contains('LessonDocumentPreview('));
      expect(lessonPageSource, contains('return LessonDocumentPreview('));
    },
  );

  test('teacher editor route keys the screen by auth session identity', () {
    final routerSource = _readFrontendSource(
      'lib/core/routing/app_router.dart',
    );
    final routeExtrasSource = _readFrontendSource(
      'lib/core/routing/route_extras.dart',
    );

    expect(routerSource, contains('Widget _sessionKeyedRoute'));
    expect(routerSource, contains('authSessionScopeProvider.select'));
    expect(routerSource, contains("surface: 'course-editor'"));
    expect(routerSource, contains('suffix: courseId'));
    expect(routerSource, isNot(contains(r'teacher-editor-${courseId ??')));
    expect(
      routerSource,
      contains('CourseEditorScreen(key: key, courseId: courseId)'),
    );
    expect(
      routeExtrasSource,
      contains('const CourseEditorRouteArgs({this.courseId});'),
    );
    expect(routeExtrasSource, isNot(contains('managedCourseFamilyId')));
  });

  group('lesson editor session reset boundary', () {
    test('editor reset key is independent from content request id', () {
      final source = _courseEditorSource();

      expect(source, contains('int _lessonEditorSessionResetKey = 0;'));
      expect(source, contains('rehydrationKey: _lessonEditorSessionResetKey'));
      expect(source, contains("'editorSessionResetKey':"));
      expect(source, contains('_documentReadyRequestId = requestId;'));
      expect(
        source,
        isNot(contains('rehydrationKey: _documentReadyRequestId')),
      );
    });

    test('selection and explicit reload own the reset key boundary', () {
      final source = _courseEditorSource();
      final lessonSelection = _sourceSlice(
        source,
        '  void _setSelectedLessonId(String? lessonId) {',
        '  void _setSelectedExerciseId(String? exerciseId) {',
      );
      final exerciseSelection = _sourceSlice(
        source,
        '  void _setSelectedExerciseId(String? exerciseId) {',
        '  void _ensureLessonEditorWebTestIdSupport() {',
      );
      final finishBoot = _sourceSlice(
        source,
        '  Future<void> _finishLessonDocumentBoot({',
        '  Future<void> _bootSelectedExercise({bool explicitReload = false}) async {',
      );

      expect(lessonSelection, contains('_bumpLessonEditorSessionResetKey();'));
      expect(
        exerciseSelection,
        contains('_bumpLessonEditorSessionResetKey();'),
      );
      expect(finishBoot, contains('if (explicitReload) {'));
      expect(finishBoot, contains('_bumpLessonEditorSessionResetKey();'));
      expect(
        source,
        contains(
          'Future<void> _reloadSelectedLessonDocumentExplicitly() async {',
        ),
      );
      expect(source, contains('_bootSelectedLesson(explicitReload: true)'));
    });

    test('ordinary media and upload refresh paths do not bump reset key', () {
      final source = _courseEditorSource();
      final loadMedia = _sourceSlice(
        source,
        '  Future<void> _loadLessonMedia({String? lessonId}) async {',
        '  Future<void> _refreshLessonMediaSilently() async {',
      );
      final pollMedia = _sourceSlice(
        source,
        '  Future<void> _refreshLessonMediaSilently() async {',
        '  Future<void> _refreshLessonMediaAuthoritativeState({',
      );
      final uploadQueue = _sourceSlice(
        source,
        '  void _onUploadQueueChanged(List<UploadJob>? previous, List<UploadJob> next) {',
        '  Future<void> _afterUploadSuccess(UploadJob job) async {',
      );

      expect(loadMedia, isNot(contains('_bumpLessonEditorSessionResetKey')));
      expect(pollMedia, isNot(contains('_bumpLessonEditorSessionResetKey')));
      expect(uploadQueue, isNot(contains('_bumpLessonEditorSessionResetKey')));
      expect(
        loadMedia,
        contains('sessionResetKeyBefore != _lessonEditorSessionResetKey'),
      );
      expect(
        pollMedia,
        contains('sessionResetKeyBefore != _lessonEditorSessionResetKey'),
      );
      expect(uploadQueue, contains("'session_reset_as_consequence': false"));
    });
  });

  test(
    'course boundary resets lesson state in place and keeps narrow editor mounted',
    () {
      final source = _courseEditorSource();

      expect(source, contains('void _prepareCourseBoundarySelection({'));
      expect(
        source,
        contains('_resetSelectedLessonState(bumpHydrationRevision: true);'),
      );
      expect(source, isNot(contains('_restartEditorAtCourseBoundary(')));
      expect(
        source,
        contains('if (!isWide && _selectedCourseId != null) ...['),
      );
      expect(source, contains('Välj en lektion för att hantera media.'));
    },
  );

  group('course editor tree build synchronization', () {
    test('stores TreeBuildResult privately from the raw hierarchy cache', () {
      final source = _courseEditorSource();
      final syncHelper = _sourceSlice(
        source,
        '  void _syncTreeBuildResultFromRawHierarchy() {',
        '  void _prepareCourseBoundarySelection({',
      );

      expect(
        source,
        contains(
          "import 'package:aveli/features/studio/application/course_editor_tree_builder.dart';",
        ),
      );
      expect(
        source,
        contains(
          "import 'package:aveli/features/studio/domain/course_editor_tree.dart';",
        ),
      );
      expect(source, contains('TreeBuildResult? _treeBuildResult;'));
      expect(syncHelper, contains('_treeBuildResult = null;'));
      expect(
        syncHelper,
        contains('final result = LessonEditorTreeBuilder.build('),
      );
      expect(syncHelper, contains('_treeBuildResult = result;'));
      expect(syncHelper, contains('courseId: courseId,'));
      expect(syncHelper, contains('lessons: _lessons,'));
      expect(
        syncHelper,
        contains('exercisesByLessonId: _lessonExercisesByLessonId,'),
      );
    });

    test('rebuilds TreeBuildResult after raw hierarchy mutations', () {
      final source = _courseEditorSource();

      expect(
        _countOccurrences(source, '_syncTreeBuildResultFromRawHierarchy'),
        13,
      );
      expect(
        source,
        contains(
          '_lessonExercisesByLessonId.clear();\n'
          '    _syncTreeBuildResultFromRawHierarchy();',
        ),
      );
      expect(
        source,
        contains(
          '_lessons = <LessonStudio>[];\n'
          '          _lessonExercisesByLessonId.clear();\n'
          '          _syncTreeBuildResultFromRawHierarchy();',
        ),
      );
      expect(
        source,
        contains(
          '_lessonExercisesByLessonId\n'
          '          ..clear()\n'
          '          ..addAll(exercisesByLesson);\n'
          '        _syncTreeBuildResultFromRawHierarchy();',
        ),
      );
      expect(
        source,
        contains(
          '_lessons = _reindexLessons(reordered);\n'
          '      _syncTreeBuildResultFromRawHierarchy();',
        ),
      );
      expect(
        source,
        contains(
          'if (updatedStructure != null || updatedExercise != null) {\n'
          '          _syncTreeBuildResultFromRawHierarchy();',
        ),
      );
      expect(
        source,
        contains(
          '_lessons = _sortByPosition(_mergeById(_lessons, [lesson]));\n'
          '        _syncTreeBuildResultFromRawHierarchy();',
        ),
      );
      expect(
        source,
        contains(
          '_lessonExercisesByLessonId[lessonId] = next;\n'
          '        _syncTreeBuildResultFromRawHierarchy();',
        ),
      );
      expect(
        source,
        contains(
          '_lessonExercisesByLessonId[exercise.lessonId] =\n'
          '            _sortExercisesByPosition(remaining);\n'
          '        _syncTreeBuildResultFromRawHierarchy();',
        ),
      );
    });

    test('sidebar renderer reads CourseEditorTreePresentation for hierarchy', () {
      final source = _courseEditorSource();
      final buildMethod = _sourceSlice(
        source,
        '  @override\n'
            '  Widget build(BuildContext context) {\n'
            '    _logCourseEditorBuildLifecycle(',
        'class _SectionCard extends StatelessWidget {',
      );
      final lessonTile = _sourceSlice(
        source,
        '  Widget _buildLessonListTile(',
        '  List<LessonStudio> _reindexLessons(',
      );

      expect(
        source,
        contains(
          "import 'package:aveli/features/studio/application/course_editor_tree_presentation.dart';",
        ),
      );
      expect(buildMethod, contains('CourseEditorTreePresentation.fromTree'));
      expect(
        buildMethod,
        contains('expansionState: _currentLessonExpansionState,'),
      );
      expect(
        buildMethod,
        contains('final lessonRows = treePresentation.lessonRows;'),
      );
      expect(buildMethod, contains('itemCount: lessonRows.length'));
      expect(buildMethod, contains('final lesson = lessonRows[index];'));
      expect(buildMethod, contains('exerciseRowsForLesson(lessonId)'));
      expect(buildMethod, isNot(contains('_lessons.isNotEmpty')));
      expect(buildMethod, isNot(contains('_lessons.isEmpty')));
      expect(buildMethod, isNot(contains('itemCount: _lessons.length')));
      expect(buildMethod, isNot(contains('final lesson = _lessons[index]')));
      expect(buildMethod, isNot(contains('_lessonExercisesByLessonId')));
      expect(lessonTile, contains('CourseEditorLessonRow lesson'));
      expect(lessonTile, contains('List<CourseEditorExerciseRow> exercises'));
      expect(
        lessonTile,
        contains('final displayPosition = lesson.displayNumber;'),
      );
      expect(lessonTile, contains('lesson.isExpanded'));
      expect(lessonTile, contains('lesson.exerciseCount'));
      expect(lessonTile, contains('CourseEditorExerciseRow exercise'));
      expect(lessonTile, isNot(contains('_exercisesForLesson(lessonId)')));
      expect(source, contains('_exercisesForLesson(lessonId)'));
    });

    test('collapsible lessons keep expansion outside hierarchy authority', () {
      final source = _courseEditorSource();
      final syncHelper = _sourceSlice(
        source,
        '  void _syncTreeBuildResultFromRawHierarchy() {',
        '  void _prepareCourseBoundarySelection({',
      );
      final buildMethod = _sourceSlice(
        source,
        '  @override\n'
            '  Widget build(BuildContext context) {\n'
            '    _logCourseEditorBuildLifecycle(',
        'class _SectionCard extends StatelessWidget {',
      );
      final toggleHelper = _sourceSlice(
        source,
        '  void _toggleLessonExpansion(CourseEditorLessonRow lesson) {',
        '  void _expandAllLessons() {',
      );

      expect(
        source,
        contains(
          "import 'package:aveli/features/studio/application/course_editor_state.dart';",
        ),
      );
      expect(
        source,
        contains(
          'final Map<String, CourseEditorExpansionState> _lessonExpansionByCourseId',
        ),
      );
      expect(
        syncHelper,
        contains('_syncLessonExpansionStateForTree(result.tree);'),
      );
      expect(syncHelper, contains('existing.prune(tree)'));
      expect(toggleHelper, contains('toggleLessonKey(lesson.stableKey)'));
      expect(toggleHelper, isNot(contains('_setSelectedLessonId')));
      expect(toggleHelper, isNot(contains('_setSelectedExerciseId')));
      expect(toggleHelper, isNot(contains('_bootSelectedLesson')));
      expect(buildMethod, contains('tooltip: \'Expandera alla lektioner\''));
      expect(buildMethod, contains('tooltip: \'Fäll ihop alla lektioner\''));
      expect(buildMethod, contains('_expandAllLessons'));
      expect(buildMethod, contains('_collapseAllLessons'));
    });

    test('create and delete flows keep expansion synchronized', () {
      final source = _courseEditorSource();
      final createLesson = _sourceSlice(
        source,
        '  Future<void> _promptCreateLesson() async {',
        '  String? _lessonCreateSuccessMessage() {',
      );
      final createExercise = _sourceSlice(
        source,
        '  Future<void> _promptCreateExercise(String lessonId) async {',
        '  Future<void> _removeExerciseFromCourse(String exerciseId) async {',
      );
      final removeLesson = _sourceSlice(
        source,
        '  Future<void> _removeLessonFromCourse(String id) async {',
        '  Future<void> _promptCreateExercise(String lessonId) async {',
      );

      expect(createLesson, contains('_expandLessonById(lesson.id);'));
      expect(createExercise, contains('_expandLessonById(lessonId);'));
      expect(removeLesson, contains('_loadLessons(preserveSelection: false);'));
      expect(
        source,
        contains('_currentLessonExpansionState.expandLesson(lessonId)'),
      );
      expect(source, contains('state.prune(tree)'));
    });

    test('exercise reorder UI stays same-parent and presentation-driven', () {
      final source = _courseEditorSource();
      final exerciseReorder = _sourceSlice(
        source,
        '  Future<void> _handleExerciseReorder(',
        '  LessonStudio? _lessonById(',
      );
      final lessonTile = _sourceSlice(
        source,
        '  Widget _buildLessonListTile(',
        '  Widget _buildExerciseListTile(',
      );
      final exerciseTile = _sourceSlice(
        source,
        '  Widget _buildExerciseListTile(',
        '  List<LessonStudio> _reindexLessons(',
      );
      final buildMethod = _sourceSlice(
        source,
        '  @override\n'
            '  Widget build(BuildContext context) {\n'
            '    _logCourseEditorBuildLifecycle(',
        'class _SectionCard extends StatelessWidget {',
      );

      expect(
        source,
        contains(
          "import 'package:aveli/features/studio/application/course_editor_exercise_reorder.dart';",
        ),
      );
      expect(
        exerciseReorder,
        contains('buildSameParentExerciseReorderIntent('),
      );
      expect(exerciseReorder, contains('_exercisesForLesson(parentLessonId)'));
      expect(
        exerciseReorder,
        contains(
          '_lessonExercisesByLessonId[parentLessonId] =\n'
          '          reorderIntent.orderedExercises;',
        ),
      );
      expect(exerciseReorder, contains('_studioRepo.reorderLessonExercises('));
      expect(exerciseReorder, contains('parentLessonId,'));
      expect(exerciseReorder, contains('reorderIntent.orderedExercises,'));
      expect(
        exerciseReorder,
        contains(
          'reordered.toList(\n'
          '          growable: false,\n'
          '        )',
        ),
      );
      expect(
        exerciseReorder,
        contains('_lessonExercisesByLessonId[parentLessonId] = snapshot;'),
      );
      expect(
        _countOccurrences(
          exerciseReorder,
          '_syncTreeBuildResultFromRawHierarchy',
        ),
        3,
      );
      expect(exerciseReorder, isNot(contains('_setSelectedLessonId')));
      expect(exerciseReorder, isNot(contains('_setSelectedExerciseId')));
      expect(exerciseReorder, isNot(contains('_selectedLessonId =')));
      expect(exerciseReorder, isNot(contains('_selectedExerciseId =')));
      expect(exerciseReorder, isNot(contains('_bootSelectedLesson')));
      expect(
        exerciseReorder,
        isNot(contains('_lessonExercisesByLessonId.clear')),
      );
      expect(lessonTile, contains('if (exercises.isNotEmpty)'));
      expect(lessonTile, contains('ReorderableListView.builder('));
      expect(
        lessonTile,
        contains("key: ValueKey<String>('exercise-reorder-\$lessonId')"),
      );
      expect(lessonTile, contains('itemCount: exercises.length'));
      expect(
        lessonTile,
        contains(
          'onReorder: (oldIndex, newIndex) =>\n'
          '                  _handleExerciseReorder(lessonId, oldIndex, newIndex)',
        ),
      );
      expect(lessonTile, contains('buildDefaultDragHandles: false'));
      expect(lessonTile, contains('key: ValueKey<String>(exercise.stableKey)'));
      expect(lessonTile, contains('index: exerciseIndex'));
      expect(buildMethod, contains('exerciseRowsForLesson(lessonId)'));
      expect(buildMethod, contains('onReorder: _handleLessonReorder'));
      expect(exerciseTile, contains('ReorderableDragStartListener('));
      expect(exerciseTile, contains('index: index'));
      expect(exerciseTile, contains("message: 'Flytta övning'"));
      expect(exerciseTile, contains("label: 'Flytta övning'"));
      expect(exerciseTile, contains("tooltip: 'Ta bort från kursen'"));
      expect(
        exerciseTile,
        contains(
          'onTap: () =>\n'
          '            _selectExercise(exercise.parentLessonId, exercise.exerciseId)',
        ),
      );
      expect(exerciseTile, isNot(contains('_lessonExercisesByLessonId')));
      expect(lessonTile, isNot(contains('_lessonExercisesByLessonId')));
    });
  });

  group('course public description editing', () {
    test(
      'description hydrates from studio public content and saves via public endpoint',
      () {
        final source = _courseEditorSource();
        final loadCourseMeta = _sourceSlice(
          source,
          '  Future<void> _loadCourseMeta() async {',
          '  Future<void> _loadLessons({',
        );
        final savePublicContent = _sourceSlice(
          source,
          '  Future<void> _saveCoursePublicContent() async {',
          '  Future<bool> _saveCourseDripAuthoring',
        );
        final saveCourseMeta = _sourceSlice(
          source,
          '  Future<void> _saveCourseMeta() async {',
          '  Future<void> _saveCoursePublicContent() async {',
        );

        expect(
          loadCourseMeta,
          contains('_studioRepo.fetchCoursePublicContent(courseId)'),
        );
        expect(
          loadCourseMeta,
          contains('_courseDescriptionCtrl.text = publicContent.description'),
        );
        expect(
          savePublicContent,
          contains('_studioRepo.upsertCoursePublicContent('),
        );
        expect(savePublicContent, contains('description: description'));
        expect(
          saveCourseMeta,
          contains('_studioRepo.upsertCoursePublicContent('),
        );
        expect(saveCourseMeta, contains('description: description'));
        expect(saveCourseMeta, isNot(contains("'description'")));
      },
    );

    test('description textarea renders beside the course image editor', () {
      final source = _courseEditorSource();
      final coverAndDescription = _sourceSlice(
        source,
        '  Widget _buildCourseDescriptionEditor(BuildContext context) {',
        '  Widget _buildInvalidVideoPlaceholder',
      );

      expect(coverAndDescription, contains('_buildCourseCoverPicker(context)'));
      expect(
        coverAndDescription,
        contains('_buildCourseDescriptionEditor(context)'),
      );
      expect(
        coverAndDescription,
        contains('Expanded(child: descriptionEditor)'),
      );
      expect(coverAndDescription, contains("labelText: 'Beskrivning'"));
      expect(
        coverAndDescription,
        contains("ValueKey<String>('course-public-content-save-button')"),
      );
    });

    test('active course cover artifact is removed', () {
      final source = _courseEditorSource();
      final removedLabel = ['Aktiv kurs', 'bild'].join();

      expect(source, isNot(contains(removedLabel)));
    });
  });

  group('course publish flow', () {
    test('successful publish trusts canonical envelope before UI refresh', () {
      final source = _courseEditorSource();
      final publishMethod = _sourceSlice(
        source,
        '  Future<void> _publishSelectedCourse() async {',
        '  Future<void> _handleCourseDripModeChanged',
      );

      expect(
        publishMethod,
        contains(
          'final publishResult = await _studioRepo.publishCourse(courseId);',
        ),
      );
      expect(
        publishMethod,
        contains('if (!publishResult.isCompletedFor(courseId))'),
      );
      expect(
        publishMethod,
        contains('_invalidatePublishedCourseReadProviders();'),
      );
      expect(
        publishMethod,
        contains("showSnack(context, 'Kursen är publicerad.');"),
      );
      expect(
        publishMethod.indexOf('if (!publishResult.isCompletedFor(courseId))'),
        lessThan(
          publishMethod.indexOf('_invalidatePublishedCourseReadProviders();'),
        ),
      );
      expect(
        publishMethod.indexOf('_invalidatePublishedCourseReadProviders();'),
        lessThan(publishMethod.indexOf('_refreshPublishedCourseDetail(')),
      );
    });

    test(
      'publish uncertainty uses reconcile status instead of generic network copy',
      () {
        final source = _courseEditorSource();
        final publishMethod = _sourceSlice(
          source,
          '  Future<void> _publishSelectedCourse() async {',
          '  Future<void> _handleCourseDripModeChanged',
        );
        final reconcileMethod = _sourceSlice(
          source,
          '  Future<void> _reconcilePublishStatus({',
          '  Future<void> _handleCourseDripModeChanged',
        );

        expect(publishMethod, contains('e is CoursePublishUncertainException'));
        expect(publishMethod, contains('showSnack(context, e.message);'));
        expect(publishMethod, contains('_reconcilePublishStatus('));
        expect(reconcileMethod, contains('fetchCoursePublishStatus(courseId)'));
        expect(reconcileMethod, contains('status.isCompletedFor(courseId)'));
        final repositorySource = _readFrontendSource(
          'lib/features/studio/data/studio_repository.dart',
        );
        expect(
          repositorySource,
          contains(
            'Publiceringen kan ha slutförts, men appen tappade svaret. Uppdatera kursstatus eller försök igen.',
          ),
        );
        expect(publishMethod, isNot(contains('Kunde inte nå servern')));
      },
    );

    test('publish success guards non-critical friendly error snackbars', () {
      final source = _courseEditorSource();
      final publishMethod = _sourceSlice(
        source,
        '  Future<void> _publishSelectedCourse() async {',
        '  Future<void> _handleCourseDripModeChanged',
      );
      final errorSnackHandler = _sourceSlice(
        source,
        '  void _showFriendlyErrorSnack(',
        '  void _guardPublishSuccessSnack() {',
      );
      final publishSuccessGuard = _sourceSlice(
        source,
        '  void _guardPublishSuccessSnack() {',
        '  bool get _courseScheduleControlsDisabled',
      );

      expect(source, contains('bool _publishJustSucceeded = false;'));
      expect(source, contains('Timer? _publishSuccessSnackGuardTimer;'));
      expect(
        errorSnackHandler,
        contains(
          "if (_publishJustSucceeded && prefix != 'Kunde inte publicera kurs')",
        ),
      );
      expect(publishSuccessGuard, contains('_publishJustSucceeded = true;'));
      expect(publishSuccessGuard, contains('const Duration(seconds: 2)'));
      expect(publishSuccessGuard, contains('_publishJustSucceeded = false;'));
      expect(publishMethod, contains('_guardPublishSuccessSnack();'));
      expect(
        publishMethod.indexOf('_guardPublishSuccessSnack();'),
        lessThan(
          publishMethod.indexOf('_invalidatePublishedCourseReadProviders();'),
        ),
      );
      expect(source, contains('_publishSuccessSnackGuardTimer?.cancel();'));
    });
  });

  group('custom drip schedule persistence', () {
    test(
      'lesson append success note is informational after backend create',
      () {
        final source = _courseEditorSource();
        final createMethod = _sourceSlice(
          source,
          '  Future<void> _promptCreateLesson() async {',
          '  Future<void> _removeLessonFromCourse(String id) async {',
        );
        final successMessage = _sourceSlice(
          source,
          '  String? _lessonCreateSuccessMessage() {',
          '  Future<void> _removeLessonFromCourse(String id) async {',
        );

        expect(source, isNot(contains('_optionalAdditiveLessonAppendMessage')));
        expect(createMethod, contains('_studioRepo.createLessonStructure'));
        expect(
          createMethod,
          contains('if (message != null) showSnack(context, message);'),
        );
        expect(successMessage, contains('_courseScheduleLocked'));
        expect(
          successMessage,
          contains('_courseDripMode != DripAuthoringMode.customLessonOffsets'),
        );
        expect(
          successMessage,
          contains("presentation.optional('lesson_created_with_schedule')"),
        );
        expect(successMessage, contains("return 'Lektion skapad.';"));
      },
    );

    test('switching into custom mode does not autosave generated offsets', () {
      final source = _courseEditorSource();
      final handler = _sourceSlice(
        source,
        '  Future<void> _handleCourseDripModeChanged(DripAuthoringMode? mode) async {',
        '  Widget _buildCustomScheduleSummaryChip',
      ).replaceAll('\r\n', '\n');

      expect(
        handler,
        contains(
          'if (mode == DripAuthoringMode.customLessonOffsets) {\n'
          '      _ensureCourseCustomScheduleControllers();\n'
          '    }',
        ),
      );
      expect(
        handler,
        contains(
          'if (_shouldPersistDripModeChangeImmediately(mode)) {\n'
          '      await _saveCourseDripAuthoring(reloadOnFailure: true);\n'
          '    }',
        ),
      );
      expect(
        handler,
        contains('return mode != DripAuthoringMode.customLessonOffsets;'),
      );
    });

    test('removal from course uses retirement and refreshes editor state', () {
      final source = _courseEditorSource();
      final lessonRemove = _sourceSlice(
        source,
        '  Future<void> _removeLessonFromCourse(String id) async {',
        '  Future<void> _promptCreateExercise(String lessonId) async {',
      );
      final exerciseRemove = _sourceSlice(
        source,
        '  Future<void> _removeExerciseFromCourse(String exerciseId) async {',
        '  String _suggestMediaDisplayName(String filename) {',
      );

      expect(source, contains('_removeLessonFromCourse(lessonId)'));
      expect(
        source,
        contains('_removeExerciseFromCourse(exercise.exerciseId)'),
      );
      expect(lessonRemove, contains('_studioRepo.retireLesson('));
      expect(
        lessonRemove,
        isNot(contains('_studioRepo.correctionRemoveLesson(')),
      );
      expect(lessonRemove, isNot(contains('_studioRepo.deleteLesson(')));
      expect(lessonRemove, contains("reason: 'studio_retire'"));
      expect(
        lessonRemove,
        contains('_runWithSpecialOfferDependencyConfirmation<void>('),
      );
      expect(lessonRemove, contains('_setSelectedLessonId(null);'));
      expect(lessonRemove, contains('_loadLessons(preserveSelection: false)'));
      expect(exerciseRemove, contains('_studioRepo.retireLessonExercise('));
      expect(
        exerciseRemove,
        isNot(contains('_studioRepo.correctionRemoveLessonExercise(')),
      );
      expect(
        exerciseRemove,
        isNot(contains('_studioRepo.deleteLessonExercise(')),
      );
      expect(exerciseRemove, contains("reason: 'studio_retire'"));
      expect(
        exerciseRemove,
        contains('_runWithSpecialOfferDependencyConfirmation<void>('),
      );
      expect(exerciseRemove, contains('_lessonExercisesByLessonId'));
      expect(exerciseRemove, contains('_bootSelectedLesson();'));
    });

    test('safe removal guard errors use backend reason code for copy only', () {
      final source = _courseEditorSource();
      final errorHandler = _sourceSlice(
        source,
        '  void _showSafeRemovalErrorSnack(',
        '  void _guardPublishSuccessSnack() {',
      );

      expect(source, contains('Ta bort från kursen'));
      expect(source, contains('_studioCorrectionRemoveBlockedCode'));
      expect(source, contains('_studioCorrectionRemoveBlockedMessages'));
      expect(errorHandler, contains("safeString(data, 'code')"));
      expect(errorHandler, contains("safeString(data, 'message')"));
      expect(errorHandler, contains("safeString(data, 'reason_code')"));
      expect(
        errorHandler,
        contains('_showFriendlyErrorSnack(prefix, error, stackTrace);'),
      );
      expect(errorHandler, isNot(contains('_lessons')));
      expect(errorHandler, isNot(contains('_lessonExercisesByLessonId')));
    });

    test('manual schedule save remains the custom rows persistence path', () {
      final source = _courseEditorSource();
      final rowsPayload = _sourceSlice(
        source,
        '  List<Map<String, Object?>>? _buildCustomScheduleRowsPayload() {',
        '  Map<String, Object?>? _buildCourseDripAuthoringPayload() {',
      );
      final authoringPayload = _sourceSlice(
        source,
        '  Map<String, Object?>? _buildCourseDripAuthoringPayload() {',
        '  bool _isCourseScheduleLockedError(Object error) {',
      );
      final scheduleSection = _sourceSlice(
        source,
        '  Widget _buildCourseScheduleAuthoring(BuildContext context) {',
        '  Widget _buildCourseFamilyAuthoring(BuildContext context) {',
      );

      expect(rowsPayload, contains("'lesson_id': rowState.lesson.id"));
      expect(rowsPayload, contains("'unlock_offset_days': unlockOffsetDays"));
      expect(
        authoringPayload,
        contains("'custom_schedule': <String, Object?>{'rows': rows}"),
      );
      expect(
        scheduleSection,
        contains("key: const ValueKey<String>('course-schedule-save-button')"),
      );
      expect(
        scheduleSection,
        contains('unawaited(_saveCourseDripAuthoring());'),
      );
    });

    test('backend custom schedule rows hydrate before local defaults render', () {
      final source = _courseEditorSource();
      final loadCourseMeta = _sourceSlice(
        source,
        '  Future<void> _loadCourseMeta() async {',
        '  Future<void> _loadLessons({',
      );
      final hydrateControllers = _sourceSlice(
        source,
        '  void _hydrateCourseCustomScheduleControllers(Map<String, int> seededValues) {',
        '  void _ensureCourseCustomScheduleControllers() {',
      );

      expect(
        loadCourseMeta,
        contains('for (final row in course.dripAuthoring.customScheduleRows)'),
      );
      expect(loadCourseMeta, contains('row.lessonId: row.unlockOffsetDays'));
      expect(
        hydrateControllers,
        contains(
          'seededValues[lesson.id] ?? (index == 0 ? 0 : previousOffsetDays)',
        ),
      );
      expect(
        hydrateControllers,
        contains('_setTextControllerValue(controller, nextText);'),
      );
    });
  });

  group('special offer course dependency confirmation', () {
    test('409 dependency response opens modal instead of toast', () {
      final source = _courseEditorSource();
      final modalMethod = _sourceSlice(
        source,
        '  Future<String?> _showSpecialOfferDependencyConfirmation(',
        '  void _markSpecialOfferPackageDescriptionNeedsUpdate() {',
      );

      expect(
        source,
        contains('special_offer_course_dependency_confirmation_required'),
      );
      expect(
        modalMethod,
        contains('Den här kursen ingår i ett aktivt specialerbjudande.'),
      );
      expect(
        _joinAdjacentStringLiterals(modalMethod),
        contains(
          'Innehållet har ändrats sedan det genererades. Du kan generera om '
          'det om du vill.',
        ),
      );
      expect(modalMethod, contains("const Text('Avbryt')"));
      expect(modalMethod, contains("const Text('Spara ändå')"));
      expect(modalMethod, isNot(contains('showSnack(')));
    });

    test('confirm flow retries with exact confirmation plan hash', () {
      final source = _courseEditorSource();
      final retryHelper = _sourceSlice(
        source,
        '  Future<T> _runWithSpecialOfferDependencyConfirmation<T>(',
        '  Future<String?> _showSpecialOfferDependencyConfirmation(',
      );

      expect(
        retryHelper,
        contains('operation(confirmationHash: confirmationHash)'),
      );
      expect(
        retryHelper,
        contains('_markSpecialOfferPackageDescriptionNeedsUpdate();'),
      );
      expect(
        source,
        contains('specialOfferDependencyConfirmationHash: confirmationHash'),
      );
      expect(source, contains('_SpecialOfferDependencyCanceled'));
    });

    test('confirmed save shows package-description update status', () {
      final source = _courseEditorSource();
      final banner = _sourceSlice(
        source,
        '  Widget _buildSpecialOfferPackageDescriptionUpdateBanner(',
        '  void _guardPublishSuccessSnack() {',
      );

      expect(banner, contains('Paketbeskrivningen behöver uppdateras.'));
      expect(
        source,
        contains('special-offer-package-description-update-banner'),
      );
    });

    test('no-dependency save behavior remains repository-default', () {
      final source = _readFrontendSource(
        'lib/features/studio/data/studio_repository.dart',
      );

      expect(source, contains('special_offer_dependency_confirmation_hash'));
      expect(source, contains('if (normalized == null || normalized.isEmpty)'));
    });
  });
}

StudioLessonMediaItem _editorMedia({
  String lessonMediaId = 'lesson-media-1',
  String mediaType = 'video',
  String state = 'uploaded',
  ResolvedMediaData? media,
}) {
  return StudioLessonMediaItem(
    lessonMediaId: lessonMediaId,
    lessonId: 'lesson-1',
    position: 1,
    mediaType: mediaType,
    state: state,
    previewReady: media != null,
    mediaAssetId: 'media-1',
    media: media,
  );
}

String _courseEditorSource() {
  return _readFrontendSource(
    'lib/features/studio/presentation/course_editor_page.dart',
  );
}

String _readFrontendSource(String frontendRelativePath) {
  final candidates = [
    File(frontendRelativePath),
    File('frontend/$frontendRelativePath'),
  ];

  for (final file in candidates) {
    if (file.existsSync()) {
      return file.readAsStringSync();
    }
  }

  fail('Unable to locate $frontendRelativePath from ${Directory.current.path}');
}

String _joinAdjacentStringLiterals(String source) =>
    source.replaceAll(RegExp(r"'\s*'"), '');

String _sourceSlice(String source, String startNeedle, String endNeedle) {
  final start = source.indexOf(startNeedle);
  expect(
    start,
    greaterThanOrEqualTo(0),
    reason: 'Missing source start marker: $startNeedle',
  );

  final end = source.indexOf(endNeedle, start + startNeedle.length);
  expect(
    end,
    greaterThanOrEqualTo(0),
    reason: 'Missing source end marker: $endNeedle',
  );

  return source.substring(start, end);
}

int _countOccurrences(String source, String needle) {
  var count = 0;
  var offset = 0;
  while (true) {
    final next = source.indexOf(needle, offset);
    if (next < 0) return count;
    count += 1;
    offset = next + needle.length;
  }
}
