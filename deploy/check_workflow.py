"""Run portable four-stage behavior tests against this checkout."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

GROUPS = {
    '01 原词高光、范围与缓存': ['test_highlight_limits', 'test_highlight_cache'],
    '02 删词映射与不可覆盖版本': ['test_review', 'test_workflow'],
    '03 确认稿、时间映射与重试': ['test_stage03'],
    '03 HDR 与高位深适配策略': ['test_color_conversion.ColorProfileTest'],
    '素材识别与横屏成片选择': ['test_media_inputs.MediaPolicyTest'],
    '04 原片指纹和重新关联': ['test_draft_sources'],
    '04 剪映工程标识与人工时间线保护': [
        'test_draft_naming.DraftNamingTest.' + name for name in (
            'test_video_title_is_used_instead_of_internal_project_name',
            'test_same_title_gets_short_stable_suffix',
            'test_rename_preserves_timeline_identity_and_other_native_projects',
            'test_native_renamed_folder_is_reused_by_identity',
            'test_opaque_metadata_skips_name_sync_and_preserves_index',
            'test_safe_folder_collision_with_native_opaque_draft',
            'test_primary_labels_follow_timeline_order_and_skip_auxiliary_tracks',
            'test_legacy_opaque_timeline_reports_only_installed_main_filenames',
        )
    ],
}

if __name__ == '__main__':
    success = True
    for label, names in GROUPS.items():
        print(label, flush=True)
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
        result = unittest.TextTestRunner().run(suite)
        success = result.wasSuccessful() and result.testsRun > 0 and success
    sys.exit(0 if success else 1)
