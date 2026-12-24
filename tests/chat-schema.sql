-- Qoder Desktop conversation schema (chat_*, turn_file_*, workspaces) with no rows.
-- It exists so tests/selfcheck.py can build two throwaway installs without shipping a
-- database that contains anyone's history. Refresh it after a Qoder upgrade with:
--   python3 tests/extract-schema.py \
--       "$HOME/Library/Application Support/com.qoder.app.stable/main.sqlite" > tests/chat-schema.sql
CREATE TABLE chat_attachment_assets (
  asset_id TEXT PRIMARY KEY,
  file_name TEXT NOT NULL,
  mime_type TEXT NOT NULL,
  byte_length INTEGER NOT NULL CHECK (byte_length > 0),
  created_at TIMESTAMP NOT NULL
, last_used_run TEXT);
CREATE TABLE chat_generated_image_assets (
        asset_id TEXT PRIMARY KEY,
        mime_type TEXT NOT NULL CHECK (mime_type IN (
          'image/png', 'image/jpeg', 'image/gif', 'image/webp'
        )),
        byte_length INTEGER NOT NULL CHECK (byte_length > 0),
        created_at INTEGER NOT NULL
      );
CREATE TABLE chat_message_attachment_assets (
  session_id TEXT NOT NULL,
  message_id TEXT NOT NULL,
  attachment_id TEXT NOT NULL,
  asset_id TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL,
  PRIMARY KEY (session_id, message_id, attachment_id),
  FOREIGN KEY (session_id, message_id)
    REFERENCES chat_session_messages(session_id, message_id) ON DELETE CASCADE,
  FOREIGN KEY (asset_id)
    REFERENCES chat_attachment_assets(asset_id) ON DELETE RESTRICT
);
CREATE TABLE chat_model_preferences (
        model_key TEXT PRIMARY KEY,
        visible INTEGER NOT NULL CHECK (visible IN (0, 1)),
        context_window INTEGER CHECK (context_window IS NULL OR context_window > 0),
        reasoning_effort TEXT CHECK (reasoning_effort IS NULL OR length(trim(reasoning_effort)) > 0),
        updated_at INTEGER NOT NULL CHECK (updated_at >= 0)
      );
CREATE TABLE chat_session_active_turns (
  session_id TEXT PRIMARY KEY REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
  turn_id TEXT NOT NULL,
  app_run_id TEXT NOT NULL,
  observed_at INTEGER NOT NULL
);
CREATE TABLE chat_session_context_usage (
        session_id TEXT PRIMARY KEY,
        snapshot_json TEXT NOT NULL,
        updated_at INTEGER NOT NULL,
        FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
      );
CREATE TABLE chat_session_generated_images (
        session_id TEXT NOT NULL,
        tool_id TEXT NOT NULL,
        asset_id TEXT NOT NULL,
        file_name TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (session_id, tool_id),
        FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
        FOREIGN KEY (asset_id) REFERENCES chat_generated_image_assets(asset_id)
      );
CREATE TABLE chat_session_global_pins (
  session_id TEXT PRIMARY KEY REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
  revision INTEGER NOT NULL CHECK (revision > 0),
  pinned INTEGER NOT NULL CHECK (pinned IN (0, 1)),
  pinned_at INTEGER
);
CREATE TABLE chat_session_highlights (
        session_id TEXT PRIMARY KEY,
        identifier TEXT,
        title TEXT NOT NULL,
        description TEXT NOT NULL,
        items_json TEXT NOT NULL,
        projection_version INTEGER NOT NULL,
        projected_message_sequence INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
      );
CREATE TABLE chat_session_history_calibration (
  session_id TEXT PRIMARY KEY REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
  checkpoint_json TEXT NOT NULL
);
CREATE TABLE chat_session_history_revisions (
  session_id TEXT PRIMARY KEY REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
  revision INTEGER NOT NULL DEFAULT 0
, feedback_revision INTEGER NOT NULL DEFAULT 0);
CREATE TABLE chat_session_input_provenance (
  target_session_id TEXT NOT NULL,
  input_id TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('create', 'send')),
  initiator_session_id TEXT NOT NULL,
  initiator_session_kind TEXT NOT NULL CHECK (initiator_session_kind IN ('standard', 'sideChat')),
  initiator_title_snapshot TEXT NOT NULL,
  root_session_id TEXT NOT NULL,
  root_title_snapshot TEXT NOT NULL,
  source_turn_id TEXT NOT NULL,
  request_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('preparing', 'accepted', 'failed')),
  failure_code TEXT,
  created_at TIMESTAMP NOT NULL,
  settled_at TIMESTAMP, callback_mode TEXT NOT NULL DEFAULT 'none'
    CHECK (callback_mode IN ('none', 'supervise')), terminal_outcome_json TEXT, terminal_callback_state TEXT
    CHECK (terminal_callback_state IN ('pending', 'accepted', 'discarded')), terminal_callback_session_id TEXT, terminal_callback_settled_at TIMESTAMP, terminal_callback_reason_code TEXT, terminal_callback_boundary TEXT NOT NULL DEFAULT 'turn'
    CHECK (terminal_callback_boundary IN ('turn', 'team-root', 'team-summary')), terminal_callback_ready_at TIMESTAMP, team_root_turn_id TEXT, source_authority_endpoint_id TEXT, accepted_at_endpoint_id TEXT,
  PRIMARY KEY (target_session_id, input_id),
  FOREIGN KEY (target_session_id, input_id)
    REFERENCES chat_session_input_receipts(session_id, input_id) ON DELETE CASCADE
);
CREATE TABLE chat_session_input_receipts (
        session_id TEXT NOT NULL REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
        input_id TEXT NOT NULL,
        turn_id TEXT NOT NULL,
        fingerprint TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('accepted', 'dispatching', 'dispatched', 'failed', 'unknown')),
        result_json TEXT, plugin_origin_json TEXT, receipt_role TEXT NOT NULL DEFAULT 'authority'
    CHECK (receipt_role IN ('authority', 'observer')), hidden_agent_input INTEGER NOT NULL DEFAULT 0
  CHECK (hidden_agent_input IN (0, 1)),
        PRIMARY KEY (session_id, input_id)
      );
CREATE TABLE chat_session_input_replacements (
  session_id TEXT NOT NULL,
  input_id TEXT NOT NULL,
  replaced_message_id TEXT NOT NULL,
  replaced_turn_id TEXT NOT NULL,
  root_turn_id TEXT NOT NULL,
  PRIMARY KEY(session_id,input_id),
  FOREIGN KEY(session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
);
CREATE TABLE chat_session_mcp_app_context_asset_refs (
  account_id TEXT NOT NULL,
  session_id TEXT NOT NULL,
  instance_id TEXT NOT NULL,
  asset_id TEXT NOT NULL,
  PRIMARY KEY (account_id, session_id, instance_id, asset_id),
  FOREIGN KEY (account_id, session_id, instance_id)
    REFERENCES chat_session_mcp_app_contexts(account_id, session_id, instance_id) ON DELETE CASCADE,
  FOREIGN KEY (asset_id) REFERENCES chat_attachment_assets(asset_id)
);
CREATE TABLE chat_session_mcp_app_contexts (
  account_id TEXT NOT NULL,
  session_id TEXT NOT NULL,
  instance_id TEXT NOT NULL,
  server_id TEXT NOT NULL,
  profile_revision INTEGER NOT NULL,
  update_id TEXT NOT NULL,
  context_json TEXT NOT NULL CHECK(length(CAST(context_json AS BLOB)) <= 131072),
  byte_size INTEGER NOT NULL CHECK(byte_size > 0 AND byte_size <= 2097152),
  PRIMARY KEY (account_id, session_id, instance_id),
  FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
);
CREATE TABLE chat_session_mcp_app_globals (
  account_id TEXT NOT NULL,
  server_id TEXT NOT NULL,
  tool_name TEXT NOT NULL,
  session_id TEXT NOT NULL UNIQUE REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
  PRIMARY KEY (account_id, server_id, tool_name)
);
CREATE TABLE chat_session_messages (
        session_id TEXT NOT NULL,
        message_id TEXT NOT NULL,
        turn_id TEXT,
        sequence INTEGER NOT NULL,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'completed',
        feedback TEXT,
        source TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL, role TEXT, message_stream TEXT, voice_session_id TEXT, subtype TEXT, runtime_input_state TEXT, fork_availability TEXT, turn_started_at INTEGER, is_compaction_boundary INTEGER, has_visible_content INTEGER, payload_bytes INTEGER, payload_hash TEXT, payload_schema_version INTEGER, feedback_revision INTEGER NOT NULL DEFAULT 0, turn_credits REAL, turn_credits_request_set_id TEXT, turn_total_tokens INTEGER,
        PRIMARY KEY (session_id, message_id),
        FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
      );
CREATE TABLE chat_session_peer_projection_turns (
  session_id TEXT NOT NULL,
  turn_id TEXT NOT NULL,
  digest TEXT,
  PRIMARY KEY (session_id, turn_id),
  FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
);
CREATE TABLE chat_session_pin_authority (
  singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
  authority_id TEXT NOT NULL
);
CREATE TABLE chat_session_pin_receipts (
  request_id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
  requested_pin INTEGER NOT NULL,
  revision INTEGER NOT NULL,
  pinned INTEGER NOT NULL,
  pinned_at INTEGER,
  expires_at INTEGER NOT NULL
);
CREATE TABLE chat_session_recaps (
        session_id TEXT PRIMARY KEY,
        text TEXT NOT NULL,
        covered_message_id TEXT NOT NULL,
        source_signature TEXT NOT NULL,
        prompt_version INTEGER NOT NULL,
        model_key TEXT NOT NULL,
        updated_at INTEGER NOT NULL,
        FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
      );
CREATE TABLE chat_session_runtime_context_candidates (
  session_id TEXT NOT NULL,
  message_id TEXT NOT NULL,
  completion_times_json TEXT NOT NULL,
  PRIMARY KEY (session_id, message_id),
  FOREIGN KEY (session_id, message_id)
    REFERENCES chat_session_messages(session_id, message_id) ON DELETE CASCADE
);
CREATE VIRTUAL TABLE chat_session_search_fts USING fts5(
  normalized_text,
  content = '',
  contentless_delete = 1,
  tokenize = 'trigram'
);
CREATE TABLE chat_session_search_index_state (
  singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
  usable INTEGER NOT NULL DEFAULT 1 CHECK (usable IN (0, 1)),
  pending_count INTEGER NOT NULL DEFAULT 0 CHECK (pending_count >= 0),
  backfill_cursor INTEGER NOT NULL DEFAULT 0,
  backfill_through INTEGER NOT NULL DEFAULT 0,
  catalog_revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE chat_session_search_pending (
  row_id INTEGER PRIMARY KEY
);
CREATE TABLE chat_session_search_segments (
      row_id INTEGER PRIMARY KEY,
      session_id TEXT NOT NULL,
      message_id TEXT NOT NULL,
      turn_id TEXT NOT NULL,
      sequence INTEGER NOT NULL,
      position INTEGER NOT NULL,
      segment_id TEXT NOT NULL,
      text TEXT NOT NULL,
      normalized_text TEXT NOT NULL,
      UNIQUE (session_id, segment_id),
      FOREIGN KEY (session_id, message_id)
        REFERENCES chat_session_messages(session_id, message_id)
        ON DELETE CASCADE
    );
CREATE TABLE chat_session_search_unindexed (
  row_id INTEGER PRIMARY KEY REFERENCES chat_session_search_segments(row_id) ON DELETE CASCADE
);
CREATE TABLE chat_session_sidebar_group_memberships (
        session_id TEXT PRIMARY KEY,
        group_id TEXT NOT NULL,
        updated_at INTEGER NOT NULL,
        FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
        FOREIGN KEY (group_id) REFERENCES chat_session_sidebar_groups(group_id) ON DELETE CASCADE
      );
CREATE TABLE chat_session_sidebar_groups (
        group_id TEXT PRIMARY KEY,
        pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
        name TEXT NOT NULL,
        color TEXT NOT NULL,
        shape TEXT NOT NULL DEFAULT 'circle' CHECK (shape IN (
          'circle', 'diamond', 'square', 'triangle', 'hexagon', 'star'
        )),
        product_mode TEXT NOT NULL CHECK (product_mode IN ('coding', 'general')),
        sort_order INTEGER NOT NULL,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
      );
CREATE TABLE chat_session_sidebar_placements (
        session_id TEXT PRIMARY KEY,
        work_directory TEXT,
        sort_order INTEGER NOT NULL,
        pinned INTEGER NOT NULL DEFAULT 0,
        updated_at INTEGER NOT NULL,
        FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
      );
CREATE TABLE chat_session_update_resumptions (
  session_id TEXT PRIMARY KEY REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
  interrupted_turn_id TEXT NOT NULL,
  source_app_run_id TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE TABLE chat_sessions (
        session_id TEXT PRIMARY KEY,
        sidebar_custom_order INTEGER,
        origin_session_id TEXT,
        session_kind TEXT NOT NULL DEFAULT 'standard' CHECK (session_kind IN (
          'standard', 'sideChat', 'automationExecution'
        )),
        owner_session_id TEXT,
        side_chat_label_ordinal INTEGER,
        side_chat_lifecycle_state TEXT,
        side_chat_cleanup_state TEXT,
        side_chat_last_activity_at TIMESTAMP,
        side_chat_expires_at TIMESTAMP,
        side_chat_expired_at TIMESTAMP,
        side_chat_closed_at TIMESTAMP,
        side_chat_close_reason TEXT,
        side_chat_cleanup_failure_code TEXT,
        conversation_mode TEXT NOT NULL DEFAULT 'normal' CHECK (conversation_mode IN ('normal', 'voice')),
        product_mode TEXT NOT NULL DEFAULT 'coding' CHECK (product_mode IN ('coding', 'general')),
        title TEXT NOT NULL,
        cwd TEXT NOT NULL,
        execution_kind TEXT,
        workspace_id TEXT,
        git_branch TEXT,
        model TEXT,
        permission_mode TEXT,
        additional_direcotries TEXT NOT NULL DEFAULT '{}',
        extra_json TEXT NOT NULL DEFAULT '{}',
        created_at TIMESTAMP NOT NULL,
        updated_at TIMESTAMP NOT NULL,
        execution_target_json TEXT NOT NULL DEFAULT '{}',
        registration_json TEXT,
        archived INTEGER NOT NULL DEFAULT 0,
        unread INTEGER NOT NULL DEFAULT 0,
        archived_at TIMESTAMP,
        deleted_at TIMESTAMP
      , message_envelope_version INTEGER, initiator_peer_device_id TEXT, system_prompt TEXT, remote_execution_host_kind TEXT
  CHECK (remote_execution_host_kind IN ('ssh', 'wsl', 'peer')));
CREATE TABLE turn_file_change_files (
      change_set_id TEXT NOT NULL,
      root_id TEXT NOT NULL,
      root_label TEXT NOT NULL,
      path TEXT NOT NULL,
      display_path TEXT NOT NULL,
      operation TEXT NOT NULL CHECK (operation IN ('add', 'modify', 'delete', 'unknown')),
      before_sha256 TEXT,
      after_sha256 TEXT,
      additions INTEGER CHECK (additions IS NULL OR additions >= 0),
      deletions INTEGER CHECK (deletions IS NULL OR deletions >= 0),
      source_tools_json TEXT NOT NULL,
      rewind_tracked INTEGER NOT NULL CHECK (rewind_tracked IN (0, 1)),
      review_available INTEGER NOT NULL CHECK (review_available IN (0, 1)),
      patch_status TEXT NOT NULL DEFAULT 'unsupported' CHECK (patch_status IN (
        'available', 'expired', 'unsupported', 'degraded'
      )),
      patch_unavailable_reason TEXT,
      PRIMARY KEY (change_set_id, root_id, path),
      FOREIGN KEY (change_set_id) REFERENCES turn_file_change_sets(change_set_id) ON DELETE CASCADE
    );
CREATE TABLE turn_file_change_operations (
      operation_id TEXT PRIMARY KEY,
      change_set_id TEXT NOT NULL,
      group_id TEXT NOT NULL,
      operation TEXT NOT NULL CHECK (operation = 'rewind'),
      status TEXT NOT NULL CHECK (status = 'succeeded'),
      payload_json TEXT NOT NULL,
      created_at INTEGER NOT NULL,
      FOREIGN KEY (change_set_id) REFERENCES turn_file_change_sets(change_set_id) ON DELETE CASCADE
    );
CREATE TABLE turn_file_change_patches (
      change_set_id TEXT NOT NULL,
      root_id TEXT NOT NULL,
      path TEXT NOT NULL,
      format TEXT NOT NULL CHECK (format = 'unified-v1'),
      compression TEXT NOT NULL CHECK (compression = 'deflate-raw'),
      content BLOB NOT NULL,
      compressed_bytes INTEGER NOT NULL CHECK (compressed_bytes >= 0),
      uncompressed_bytes INTEGER NOT NULL CHECK (uncompressed_bytes >= 0),
      patch_sha256 TEXT NOT NULL,
      PRIMARY KEY (change_set_id, root_id, path),
      FOREIGN KEY (change_set_id, root_id, path)
        REFERENCES turn_file_change_files(change_set_id, root_id, path) ON DELETE CASCADE
    );
CREATE TABLE turn_file_change_sets (
      change_set_id TEXT PRIMARY KEY,
      session_id TEXT NOT NULL,
      turn_id TEXT NOT NULL,
      checkpoint_user_message_id TEXT NOT NULL,
      assistant_message_id TEXT NOT NULL,
      execution_target_json TEXT NOT NULL,
      roots_json TEXT NOT NULL,
      completion TEXT NOT NULL CHECK (completion IN ('completed', 'failed', 'interrupted')),
      coverage TEXT NOT NULL CHECK (coverage IN ('complete', 'partial')),
      ordinal INTEGER NOT NULL CHECK (ordinal > 0),
      created_at INTEGER NOT NULL,
      UNIQUE (session_id, turn_id),
      UNIQUE (session_id, ordinal),
      FOREIGN KEY (session_id) REFERENCES chat_sessions(session_id) ON DELETE CASCADE
    );
CREATE TABLE turn_file_change_unsupported (
      unsupported_id TEXT PRIMARY KEY,
      change_set_id TEXT NOT NULL,
      tool_name TEXT NOT NULL,
      reason TEXT NOT NULL CHECK (reason IN (
        'tool_not_checkpointed', 'path_outside_workspace', 'path_unavailable',
        'binary_file', 'file_too_large', 'snapshot_failed'
      )),
      root_id TEXT,
      path TEXT,
      FOREIGN KEY (change_set_id) REFERENCES turn_file_change_sets(change_set_id) ON DELETE CASCADE
    );
CREATE TABLE workspaces (
        workspace_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        workspace_source TEXT NOT NULL,
        root_paths_json TEXT NOT NULL,
        product_mode TEXT NOT NULL DEFAULT 'coding' CHECK (product_mode IN ('coding', 'general')),
        extra_json TEXT NOT NULL DEFAULT '{}',
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL,
        archived INTEGER NOT NULL DEFAULT 0,
        deleted_at INTEGER
      );
CREATE VIEW chat_session_runtime_context_candidate_source AS
SELECT session_id, message_id,
  (SELECT json_group_array(value)
   FROM json_tree(CASE WHEN json_valid(payload_json) THEN payload_json ELSE '{}' END)
   WHERE key IN ('completedAt', 'endedAt')) AS completion_times_json
FROM chat_session_messages
WHERE EXISTS (
  SELECT 1 FROM json_tree(CASE WHEN json_valid(payload_json) THEN payload_json ELSE '{}' END)
  WHERE (key = 'kind' AND value = 'qoder.recordingNote.completed')
     OR (key = 'voiceDiscussion' AND type = 'object')
);
CREATE INDEX chat_message_attachment_assets_by_asset
  ON chat_message_attachment_assets(asset_id);
CREATE INDEX chat_session_generated_images_asset
        ON chat_session_generated_images(asset_id);
CREATE INDEX chat_session_input_provenance_initiator
  ON chat_session_input_provenance(initiator_session_id, created_at DESC);
CREATE INDEX chat_session_input_provenance_pending_source
  ON chat_session_input_provenance(source_authority_endpoint_id, initiator_session_id)
  WHERE callback_mode = 'supervise' AND terminal_callback_state = 'pending';
CREATE INDEX chat_session_input_provenance_pending_supervise
  ON chat_session_input_provenance(target_session_id)
  WHERE callback_mode = 'supervise' AND terminal_callback_state = 'pending';
CREATE INDEX chat_session_input_provenance_root
  ON chat_session_input_provenance(root_session_id, created_at DESC);
CREATE INDEX chat_session_input_receipts_execution_turn
  ON chat_session_input_receipts(session_id, turn_id, input_id);
CREATE INDEX chat_session_input_receipts_hidden_agent_turn
  ON chat_session_input_receipts(session_id, turn_id)
  WHERE hidden_agent_input = 1 AND receipt_role = 'authority';
CREATE INDEX chat_session_mcp_app_context_asset
  ON chat_session_mcp_app_context_asset_refs(asset_id);
CREATE INDEX chat_session_mcp_app_context_budget
  ON chat_session_mcp_app_contexts(account_id, session_id, byte_size);
CREATE INDEX chat_session_mcp_app_context_server
  ON chat_session_mcp_app_contexts(account_id, server_id);
CREATE INDEX chat_session_mcp_app_context_session
  ON chat_session_mcp_app_contexts(session_id);
CREATE INDEX chat_session_messages_payload_schema
  ON chat_session_messages(session_id, payload_schema_version);
CREATE INDEX chat_session_messages_role_sequence
  ON chat_session_messages(session_id, role, sequence);
CREATE INDEX chat_session_messages_runtime_context_user_time
  ON chat_session_messages(session_id, created_at DESC)
  WHERE role = 'user' AND payload_schema_version = 2 AND has_visible_content = 1
    AND source != 'live-voice';
CREATE UNIQUE INDEX chat_session_messages_sequence
        ON chat_session_messages(session_id, sequence);
CREATE INDEX chat_session_messages_status
        ON chat_session_messages(status);
CREATE INDEX chat_session_messages_turn_sequence
        ON chat_session_messages(session_id, turn_id, sequence);
CREATE INDEX chat_session_pin_receipts_expiry ON chat_session_pin_receipts(expires_at);
CREATE UNIQUE INDEX chat_session_plugin_request_key
  ON chat_session_input_receipts(json_extract(plugin_origin_json, '$.requestKey'))
  WHERE plugin_origin_json IS NOT NULL;
CREATE INDEX chat_session_plugin_turn_origin
  ON chat_session_input_receipts(session_id, turn_id)
  WHERE plugin_origin_json IS NOT NULL;
CREATE INDEX chat_session_replaced_turn ON chat_session_input_replacements(session_id,replaced_turn_id);
CREATE INDEX chat_session_replacement_root ON chat_session_input_replacements(session_id,root_turn_id);
CREATE INDEX chat_session_search_segments_message
  ON chat_session_search_segments(session_id, message_id);
CREATE INDEX chat_session_search_segments_order
      ON chat_session_search_segments(session_id, sequence, position);
CREATE INDEX chat_session_sidebar_global_pins ON chat_session_sidebar_placements(session_id) WHERE pinned = 1;
CREATE INDEX chat_session_sidebar_group_memberships_group_id
        ON chat_session_sidebar_group_memberships(group_id);
CREATE INDEX chat_session_sidebar_groups_sort_order
        ON chat_session_sidebar_groups(product_mode, sort_order ASC);
CREATE INDEX chat_session_sidebar_placements_group
        ON chat_session_sidebar_placements(pinned, work_directory, sort_order ASC);
CREATE INDEX chat_sessions_attention_unread
ON chat_sessions(updated_at DESC, session_id ASC)
WHERE unread=1 AND archived=0 AND deleted_at IS NULL AND session_kind='standard';
CREATE INDEX chat_sessions_catalog_keyset
  ON chat_sessions(archived, updated_at DESC, session_id ASC)
  WHERE deleted_at IS NULL;
CREATE INDEX chat_sessions_history_scan
  ON chat_sessions(archived, session_kind, updated_at DESC, session_id ASC) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX chat_sessions_peer_shadow_identity
  ON chat_sessions(
    json_extract(
      CASE WHEN json_valid(execution_target_json) THEN execution_target_json ELSE '{}' END,
      '$.host.peerDeviceId'
    ),
    json_extract(
      CASE WHEN json_valid(extra_json) THEN extra_json ELSE '{}' END,
      '$.peerOriginSessionId'
    )
  )
  WHERE registration_json IS NULL
    AND deleted_at IS NULL
    AND json_extract(
      CASE WHEN json_valid(execution_target_json) THEN execution_target_json ELSE '{}' END,
      '$.host.peerDeviceId'
    ) IS NOT NULL
    AND json_extract(
      CASE WHEN json_valid(extra_json) THEN extra_json ELSE '{}' END,
      '$.peerOriginSessionId'
    ) IS NOT NULL;
CREATE INDEX chat_sessions_side_chat_owner
        ON chat_sessions(owner_session_id, session_kind, side_chat_lifecycle_state, side_chat_last_activity_at DESC);
CREATE INDEX chat_sessions_side_chat_startup_keyset
ON chat_sessions(created_at ASC, session_id ASC)
WHERE session_kind = 'sideChat' AND side_chat_lifecycle_state != 'closed' AND deleted_at IS NULL;
CREATE INDEX chat_sessions_updated_at
        ON chat_sessions(updated_at DESC);
CREATE INDEX chat_sessions_workspace_updated
          ON chat_sessions(workspace_id, archived, deleted_at, updated_at DESC);
CREATE INDEX turn_file_change_files_review_status
      ON turn_file_change_files(change_set_id, patch_status);
CREATE INDEX turn_file_change_operations_set
      ON turn_file_change_operations(change_set_id, created_at ASC);
CREATE INDEX turn_file_change_sets_session_created
      ON turn_file_change_sets(session_id, ordinal ASC);
CREATE INDEX turn_file_change_unsupported_set
      ON turn_file_change_unsupported(change_set_id);
CREATE INDEX workspaces_updated_at
        ON workspaces(updated_at DESC);
CREATE TRIGGER chat_attachment_reject_deleting_reference
BEFORE INSERT ON chat_message_attachment_assets
WHEN EXISTS (
  SELECT 1 FROM chat_attachment_assets WHERE asset_id = NEW.asset_id AND last_used_run = 'deleting'
)
BEGIN
  SELECT RAISE(ABORT, 'CHAT_ATTACHMENT_ASSET_DELETING');
END;
CREATE TRIGGER chat_session_history_credits_update
AFTER UPDATE OF turn_credits, turn_credits_request_set_id ON chat_session_messages
WHEN OLD.turn_credits IS NOT NEW.turn_credits OR OLD.turn_credits_request_set_id IS NOT NEW.turn_credits_request_set_id
BEGIN
  INSERT INTO chat_session_history_revisions(session_id, revision)
    VALUES (NEW.session_id, 1)
    ON CONFLICT(session_id) DO UPDATE SET revision = revision + 1;
END;
CREATE TRIGGER chat_session_history_delete
AFTER DELETE ON chat_session_messages  BEGIN
  INSERT INTO chat_session_history_revisions(session_id, revision)
    SELECT OLD.session_id, 1 WHERE EXISTS (SELECT 1 FROM chat_sessions WHERE session_id=OLD.session_id)
    ON CONFLICT(session_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER chat_session_history_feedback_update
AFTER UPDATE OF feedback, feedback_revision ON chat_session_messages
WHEN OLD.feedback IS NOT NEW.feedback OR OLD.feedback_revision IS NOT NEW.feedback_revision
BEGIN
  INSERT INTO chat_session_history_revisions(session_id, feedback_revision)
    SELECT NEW.session_id, 1 WHERE EXISTS (SELECT 1 FROM chat_sessions WHERE session_id = NEW.session_id)
    ON CONFLICT(session_id) DO UPDATE SET feedback_revision = feedback_revision + 1;
END;
CREATE TRIGGER chat_session_history_insert
AFTER INSERT ON chat_session_messages  BEGIN
  INSERT INTO chat_session_history_revisions(session_id, revision)
    SELECT NEW.session_id, 1 WHERE EXISTS (SELECT 1 FROM chat_sessions WHERE session_id=NEW.session_id)
    ON CONFLICT(session_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER chat_session_history_runtime_input_state_update
AFTER UPDATE ON chat_session_messages
WHEN OLD.runtime_input_state IS NOT NEW.runtime_input_state
  AND OLD.payload_json IS NEW.payload_json AND OLD.status IS NEW.status
  AND OLD.turn_id IS NEW.turn_id AND OLD.sequence IS NEW.sequence AND OLD.source IS NEW.source
BEGIN
  INSERT INTO chat_session_history_revisions(session_id, revision)
    SELECT NEW.session_id, 1 WHERE EXISTS (SELECT 1 FROM chat_sessions WHERE session_id = NEW.session_id)
    ON CONFLICT(session_id) DO UPDATE SET revision = revision + 1;
END;
CREATE TRIGGER chat_session_history_turn_total_tokens_update
AFTER UPDATE OF turn_total_tokens ON chat_session_messages
WHEN OLD.turn_total_tokens IS NOT NEW.turn_total_tokens
  AND OLD.turn_credits IS NEW.turn_credits
  AND OLD.turn_credits_request_set_id IS NEW.turn_credits_request_set_id
BEGIN
  INSERT INTO chat_session_history_revisions(session_id, revision)
    VALUES (NEW.session_id, 1)
    ON CONFLICT(session_id) DO UPDATE SET revision = revision + 1;
END;
CREATE TRIGGER chat_session_history_update
AFTER UPDATE ON chat_session_messages WHEN OLD.payload_json IS NOT NEW.payload_json OR OLD.status IS NOT NEW.status
  OR OLD.turn_id IS NOT NEW.turn_id OR OLD.sequence IS NOT NEW.sequence OR OLD.source IS NOT NEW.source BEGIN
  INSERT INTO chat_session_history_revisions(session_id, revision)
    SELECT NEW.session_id, 1 WHERE EXISTS (SELECT 1 FROM chat_sessions WHERE session_id=NEW.session_id)
    ON CONFLICT(session_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER chat_session_mcp_app_context_cleanup_inactive_session
AFTER UPDATE OF archived, deleted_at ON chat_sessions
WHEN NEW.archived <> 0 OR NEW.deleted_at IS NOT NULL
BEGIN
  DELETE FROM chat_session_mcp_app_contexts WHERE session_id = NEW.session_id;
END;
CREATE TRIGGER chat_session_mcp_app_context_reject_deleting_asset
BEFORE INSERT ON chat_session_mcp_app_context_asset_refs
WHEN EXISTS (
  SELECT 1 FROM chat_attachment_assets WHERE asset_id = NEW.asset_id AND last_used_run = 'deleting'
)
BEGIN
  SELECT RAISE(ABORT, 'CHAT_ATTACHMENT_ASSET_DELETING');
END;
CREATE TRIGGER chat_session_message_legacy_credits
AFTER UPDATE OF payload_json ON chat_session_messages
WHEN OLD.turn_credits IS NULL AND NEW.turn_credits IS NULL
  AND OLD.source IN ('sdk-projection', 'cli-import', 'host-projection')
  AND OLD.status <> 'streaming' AND (OLD.role IS NULL OR OLD.role = 'assistant')
  AND instr(OLD.payload_json, '"turnCredits"') > 0 AND json_valid(OLD.payload_json)
  AND json_type(OLD.payload_json, '$.turnCredits.credits') IN ('integer', 'real')
  AND json_extract(OLD.payload_json, '$.turnCredits.credits') >= 0
  AND json_type(OLD.payload_json, '$.requestSetId') = 'text'
  AND length(json_extract(OLD.payload_json, '$.requestSetId')) > 0
BEGIN
  UPDATE chat_session_messages
     SET turn_credits = json_extract(OLD.payload_json, '$.turnCredits.credits'),
         turn_credits_request_set_id = json_extract(OLD.payload_json, '$.requestSetId')
   WHERE session_id = NEW.session_id AND message_id = NEW.message_id;
END;
CREATE TRIGGER chat_session_runtime_context_candidate_insert
AFTER INSERT ON chat_session_messages BEGIN
  INSERT INTO chat_session_runtime_context_candidates (session_id, message_id, completion_times_json)
    SELECT session_id, message_id, completion_times_json
    FROM chat_session_runtime_context_candidate_source
    WHERE session_id = NEW.session_id AND message_id = NEW.message_id;
END;
CREATE TRIGGER chat_session_runtime_context_candidate_update
AFTER UPDATE OF payload_json ON chat_session_messages BEGIN
  DELETE FROM chat_session_runtime_context_candidates
    WHERE session_id = OLD.session_id AND message_id = OLD.message_id;
  INSERT INTO chat_session_runtime_context_candidates (session_id, message_id, completion_times_json)
    SELECT session_id, message_id, completion_times_json
    FROM chat_session_runtime_context_candidate_source
    WHERE session_id = NEW.session_id AND message_id = NEW.message_id;
END;
CREATE TRIGGER chat_session_search_catalog_delete AFTER DELETE ON chat_sessions BEGIN
  UPDATE chat_session_search_index_state SET catalog_revision = catalog_revision + 1 WHERE singleton = 1;
END;
CREATE TRIGGER chat_session_search_catalog_insert AFTER INSERT ON chat_sessions BEGIN
  UPDATE chat_session_search_index_state SET catalog_revision = catalog_revision + 1 WHERE singleton = 1;
END;
CREATE TRIGGER chat_session_search_catalog_update AFTER UPDATE ON chat_sessions BEGIN
  UPDATE chat_session_search_index_state SET catalog_revision = catalog_revision + 1 WHERE singleton = 1;
END;
CREATE TRIGGER chat_session_search_pending_delete AFTER DELETE ON chat_session_search_pending BEGIN
  UPDATE chat_session_search_index_state SET pending_count = pending_count - 1 WHERE singleton = 1;
END;
CREATE TRIGGER chat_session_search_pending_guard BEFORE INSERT ON chat_session_search_pending
WHEN (SELECT usable FROM chat_session_search_index_state WHERE singleton = 1) = 0 BEGIN
  SELECT RAISE(IGNORE);
END;
CREATE TRIGGER chat_session_search_pending_insert AFTER INSERT ON chat_session_search_pending BEGIN
  UPDATE chat_session_search_index_state SET pending_count = pending_count + 1 WHERE singleton = 1;
  UPDATE chat_session_search_index_state SET usable = 0 WHERE singleton = 1 AND pending_count >= 65536;
END;
CREATE TRIGGER chat_session_search_segments_delete AFTER DELETE ON chat_session_search_segments BEGIN
  INSERT OR IGNORE INTO chat_session_search_pending(row_id)
    SELECT old.row_id WHERE (SELECT usable FROM chat_session_search_index_state WHERE singleton = 1) = 1;
END;
CREATE TRIGGER chat_session_search_segments_insert AFTER INSERT ON chat_session_search_segments BEGIN
  INSERT OR IGNORE INTO chat_session_search_pending(row_id)
    SELECT new.row_id WHERE (SELECT usable FROM chat_session_search_index_state WHERE singleton = 1) = 1;
END;
CREATE TRIGGER chat_session_search_segments_update AFTER UPDATE ON chat_session_search_segments
WHEN old.normalized_text IS NOT new.normalized_text BEGIN
  INSERT OR IGNORE INTO chat_session_search_pending(row_id)
    SELECT new.row_id WHERE (SELECT usable FROM chat_session_search_index_state WHERE singleton = 1) = 1;
END;
CREATE TRIGGER chat_sessions_remote_execution_host_bind
AFTER UPDATE OF execution_target_json ON chat_sessions
WHEN OLD.remote_execution_host_kind IS NULL AND CASE WHEN json_valid(NEW.execution_target_json)
  THEN json_extract(NEW.execution_target_json, '$.host.kind') IN ('ssh', 'wsl', 'peer')
END
BEGIN
  UPDATE chat_sessions SET remote_execution_host_kind = json_extract(NEW.execution_target_json, '$.host.kind')
  WHERE session_id = NEW.session_id;
END;
CREATE TRIGGER chat_sessions_remote_execution_host_insert
AFTER INSERT ON chat_sessions
WHEN NEW.remote_execution_host_kind IS NULL AND CASE WHEN json_valid(NEW.execution_target_json)
  THEN json_extract(NEW.execution_target_json, '$.host.kind') IN ('ssh', 'wsl', 'peer')
END
BEGIN
  UPDATE chat_sessions SET remote_execution_host_kind = json_extract(NEW.execution_target_json, '$.host.kind')
  WHERE session_id = NEW.session_id;
END;
CREATE TRIGGER delete_discussion_agent_context_after_session
AFTER DELETE ON chat_sessions
BEGIN
  DELETE FROM discussion_agent_contexts WHERE session_id = OLD.session_id;
END;
CREATE TRIGGER turn_file_change_sets_cleanup_deleted_session
    AFTER UPDATE OF deleted_at ON chat_sessions
    WHEN NEW.deleted_at IS NOT NULL AND OLD.deleted_at IS NULL
    BEGIN
      DELETE FROM turn_file_change_sets WHERE session_id = NEW.session_id;
    END;
