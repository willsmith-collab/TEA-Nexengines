# Data inventory (generated 2026-10-30, read-only scan)
Format: collection | doc count [records created May 1–Oct 31 2026] | fields (sampled from up to 30 records)

TOTAL 240
allocation_config|1 inrange[updated_at]=1|_singleton,growth_dollars,growth_pct,mode,operating_dollars,operating_pct,reserve_dollars,reserve_pct,updated_at,updated_by
ally_build_list|17 inrange[created_at]=17|created_at,created_by,done,done_at,done_by,engine,id,option,order,problem,prompt,scope,screen,trace
ambassador_week_checkins|3|ambassador_name,ambassador_role,ambassador_user_id,answers,any_urgent,deleted_at,id,phase,program_week,questions_snapshot,resident_id,resident_name,submitted_at,urgent_alerts
app_config|2 inrange[at]=2|at,key,monday,posted,rolled
app_settings|2 inrange[updated_at]=2|daily_cost,key,updated_at,updated_by,voice
auth_pin_attempts|18|count,key,until
auth_pin_codes|0|
bank_accounts|1 inrange[created_at]=1|balance,created_at,created_by,id,institution,is_primary,last4,nickname,source,updated_at
billing_ledger|0|
bills|1 inrange[created_at]=1|amount,contact_id,created_at,created_by,document_id,due_date,id,memo,paid_at,paid_by,paid_from_account_id,reference,status,transaction_id,updated_at,vendor_name
c2c_baseline_drafts|7 inrange[updated_at]=7|answers,resident_id,updated_at
c2c_baseline_records|36|answers,completed_at,completed_by,completion_date,data_points,goals_generated,goals_source,id,pillar_summary,resident_id,superseded_at,version
campus_checkouts|1428 inrange[created_at]=1428|created_at,destination,distance_m,expected_return,geo_accuracy,geo_error,geofence_snapshot,geofence_status,id,lat,left_at,left_at_local,lng,note,overdue_minutes,resident_id,resident_name,returned_at,returned_at_local,returned_by_id,returned_by_name,returned_source,source
case_session_payouts|1413 inrange[created_at]=1413|agency_fallback_applied,agency_id,amount,amount_resident,amount_tea,case_manager_id,case_manager_name,case_manager_role,created_at,deleted_at,id,is_backfill,resident_id,session_date,session_id,source,status,sts_homework_task_id,sts_pillar_id,sts_program_week,updated_at,week_key
case_sessions|862 inrange[created_at]=862|_migrated_at,_migrated_by,assigned_at,assigned_by_name,assigned_by_user_id,assigned_to_email,assigned_to_name,assigned_to_user_id,assignment_history,completed_at,completed_by,created_at,created_by,deleted_at,deleted_by,duration_minutes,id,linked_checkpoint,linked_milestone_id,linked_ops_event_id,location,mirrored_event_title,mirrored_from_event_id,modality,notes,resident_id,scheduled_at,session_log,session_type,staff_user_ids,status,topic_tags,updated_at,updated_by
conduct_demerit_ledger|536 inrange[created_at]=536|_migrated_at,_migrated_by,base_points,batch_id,created_at,edit_history,id,incident_at,infraction_code,infraction_examples,infraction_label,infraction_tier,infraction_tier_label,manual_page,manual_section,points,recorded_by_email,recorded_by_id,recorded_by_name,recorded_by_role,requires_cao_audit,resident_id,self_reported,severity,signed_at,signed_pdf_vault_id,signing_status,soap_note,triggers_discharge,updated_at,void_reason,voided_at,voided_by_email
contact_notes|9 inrange[created_at]=9|author_id,author_name,author_role,body,contact_id,created_at,deleted_at,id
content_labels|0|
crm_action_links|0|
crm_contacts|0|
crm_response_links|0|
crm_timeline_events|0|
cv_hours|1 inrange[created_at]=1|company,created_at,date,hours,id,notes,resident_id,resident_name,status,vendor_id,vendor_name
cv_invoices|0|
cv_sessions|16 inrange[created_at]=16|created_at,id,revoked_at,token_hash,vendor_id
cv_vendors|1 inrange[created_at]=1|company,created_at,created_by,email,fin_vendor_id,id,last_login_at,mobile_phone_enc,mobile_phone_hash,mobile_phone_last4,name,onboarded_at,pin_hash,pin_updated_at,resident_ids,status,updated_at
demerit_batches|571 inrange[created_at]=571|_migrated_at,_migrated_by,bed_label,created_at,id,pdf_sha256,pre_points,pre_score,property_label,recorded_by_email,recorded_by_id,recorded_by_name,requires_cao_audit,resident_id,resident_name,resident_signature,row_ids,self_reported,signed_at,signed_pdf_vault_id,soap_note,staff_signature,status,total_points,triggers_discharge
demo_call_requests|0|
demo_clicks|19 inrange[at]=0|at,ip,source
demo_directory|3 inrange[created_at]=3|accent_color,access_code,archived,brief_id,business_name,created_at,id,notes,phase_titles,slug,template,updated_at,voice_id
demo_intros|1 inrange[updated_at]=1|headline,logo_path,logo_type,logo_version,slug,tagline,updated_at
demo_share_links|0|
demo_tour_cards|48 inrange[created_at]=48|archived,card_id,created_at,hint,icon_key,id,phase,position,slug,title,updated_at
demo_tour_lines|59|slug,step,text,version
doc_assignments|0|
doc_config|442 inrange[at]=441|at,key,updated_at,updated_by,values
doc_documents|0|
doc_folders|0|
doc_library|23 inrange[created_at]=25|archive_reason,archived_at,archived_by,audience,created_at,created_by,fields,fields_by,file,id,kind,min_version,ready,required,status,title,updated_at,version,versions
doc_profiles|20 inrange[updated_at]=1|completed_at,confirmed_by,person_id,person_type,updated_at,updated_by,values
doc_requests|671|file_sha256,fills_enc,id,ip,kind,library_id,min_version,nonce,person_email,person_id,person_name,person_type,reminders,seal,sent_at,sent_by,signed_at,signed_at_local,signed_path,signed_sha256,status,title,typed_name,user_agent,version
doc_signatures|0|
doc_templates|6 inrange[created_at]=6|base_prompt,created_at,created_by,description,document_type,history,id,org_header,seed_key,status,template_name,updated_at,variable_fields
document_signatures|766|_blob_sha,_migrated_at,_migrated_by,document_payload_hash,document_type,dual_party,id,ip_address,legal_name,mode,nonce,resident_id,resident_signature,signature_image_data_url,signature_image_sha256,signature_image_storage_path,signed_at,signer_email,signer_role,signer_user_id,tamper_seal,typed_value,user_agent
documents|0|
fin_agency_distributions|0|
fin_archived_funds|106 inrange[created_at]=106|adjusted_at,adjusted_by,adjustments,amount,bucket,created_at,created_by,id,resident_id,status,sweep_txn_id
fin_assessments|82 inrange[at]=82|amount,at,kind,monday,resident_id,txn_id,week
fin_audit_log|408 inrange[at]=408|action,added,amount,at,by,count,errors,id,invoice_id,left,left_for_review,lines,links,marked_fine,paycheck,paychecks,paychecks_deleted,reason,reference,removed,statement_groups_removed,statement_id,statement_lines,voided,voided_amount,voids
fin_bank_ledger|0|
fin_bank_transactions|2 inrange[created_at]=2|account,amount,archived,bank_account_id,bill_id,category,created_at,created_by,date,direction,external_id,id,name,notes,pending,raw,removed,source,updated_at,updated_by
fin_clearinghouse|0|
fin_director_credits|0|
fin_distributions|0|
fin_dues_deferrals|428 inrange[at]=428|at,by,kind,resident_id,source,week
fin_dues_first_week|155 inrange[at]=155|at,resident_id,week
fin_dues_week_fixes|15 inrange[at]=15|action,after,amount,at,before,by,changed_weeks,delta,field,from_bucket,id,note,partly_reversed,partly_reversed_by_fix,resident_id,reverts,target,to_bucket,txn_ids,undo_id,via,was,week,what
fin_expected_paychecks|9 inrange[created_at]=9|amount,created_at,id,invoice_id,invoice_number,pay_date,period_end,period_start,resident_id,resident_name,status,vendor_id,vendor_name
fin_expenses|1 inrange[created_at]=1|amount,approvals,archived,category,category_migrated_at,category_migrated_from,created_at,description,id,incurred_at,status,submitted_by,updated_at,updated_by,vendor
fin_flow_reviews|190 inrange[at]=190|at,by,key,note
fin_fund_requests|2 inrange[created_at]=2|amount_approved,amount_requested,approved_at,approved_by,created_at,created_by,denial_reason,disbursed_at,document_url,engine_recommendation,history,id,notes,purpose,request_date,resident_id,status,void_reason,voided_at,voided_by
fin_funding_events|1512|amount,bucket,changed_at,changed_by,from,id,invoice_id,invoice_line_id,reason,reference_id,resident_id,status,txn_id
fin_invoice_lines|348 inrange[created_at]=348|agency_overhead,bill_rate,bucket,created_at,description,engine_recommendation,id,invoice_id,line_bill,line_pay,line_total,paycheck_id,quantity,resident_id,resident_name,unit_amount
fin_invoices|140 inrange[created_at]=140|approved_at,approved_by,archive_reason,archived,archived_at,archived_by,created_at,created_by,cycle,document_content_type,document_name,document_path,document_url,engine_recommendation,flow,id,invoice_date,invoice_number,legacy,legacy_import,memo,paid_amount,paid_at,paid_by,pay_date,payments,period_end,period_start,resident_ids,self_reported,status,submitted_at,submitted_by,total_amount,updated_at,vendor_id,void_reason,voided,voided_at,voided_by
fin_landlord_escrow|206 inrange[created_at]=206|amount,created_at,cycle,employer_name,id,kind,legacy,legacy_import,legacy_paycheck_id,notes,occurred_at,resident_id,resident_name,source,vendor_id
fin_landlord_passthrough|4 inrange[at]=4|at,by,checked,cleared,key,rent,resident_id,week
fin_landlord_reimbursables|7 inrange[created_at]=7|amount,applied_at,applied_invoice_id,created_at,created_by,description,id,legacy,legacy_import,occurred_at,status,vendor_id
fin_ledger_diff|1 inrange[at]=1|at,by,decision,id,new_cm,new_rent,note,old_cm,old_rent,resident_id,txn_ids,week
fin_legacy_session_payouts|1393 inrange[created_at]=1393|agency_id,amount,amount_resident,amount_tea,case_manager_name,created_at,id,legacy,legacy_import,legacy_status,payable,resident_id,session_date,source,status,sts_pillar_id,sts_program_week,week_key
fin_legacy_summaries|124 inrange[updated_at]=124|gross_gap,live_paychecks,old_portal,portal_fetched_at,resident_id,source,updated_at
fin_org_ledger_adj|2 inrange[at]=2|at,by,case_management,cleared,history,key,reason,rent,resident_id
fin_pay_source_pins|21|mode,resident_id,set_at,set_by
fin_paychecks|438 inrange[created_at]=438|archive_reason,archived,archived_at,archived_by,correction_txn_ids,created_at,employer,engine_recommendation,flagged_at,flagged_by,gross_amount,history,id,invoice_id,invoice_line_id,invoice_link,ledger_already_posted,ledger_corrected,ledger_txn_ids,legacy,legacy_import,notes,pay_period_end,pay_period_start,resident_id,self_reported_at,self_reported_by,source,source_info,split,status,updated_at,vendor_check_id,vendor_received_at,vendor_recorded_by,vendor_status,verified_at,verified_by,voided_at,voided_by
fin_payroll|0|
fin_pc_placement|0|
fin_pc_truth|49 inrange[created_at]=49|created_at,gross_gap,id,resident_id,run_id,status,superseded,updated_at,week,winner
fin_penalties|2 inrange[created_at]=2|amount,created_at,engine_recommendation,id,issued_at,issued_by,ledger_txn_id,penalty_type,reason,reference_id,reference_type,resident_id,review_notes,reviewed_at,reviewed_by,status,voided
fin_portal_reports|0|
fin_program_fees|0|
fin_program_spend|630 inrange[created_at]=630|amount,archived,archived_at,archived_reason,category,created_at,created_by,date,description,earned,from_to,id,reference,section,statement_id,status
fin_rent_roll|37 inrange[created_at]=37|amount_due,archive_note,archive_reason,archived,archived_at,archived_by,cleared_as_mistake,created_at,created_by,document_url,engine_recommendation,history,id,period_end,period_start,resident_id,status,void_reason,waive_reason,waived_amount,waived_at,waived_by
fin_reserve_movements|1 inrange[at]=1|amount,at,id,rate,source_amount,source_name,source_tx_id,type
fin_resident_expenses|1 inrange[created_at]=1|amount,category,created_at,id,note,resident_id,source,spent_on
fin_savings_requests|21 inrange[created_at]=21|amount,created_at,engine_recommendation,id,ledger_already_posted,ledger_txn_ids,legacy,legacy_import,reason,request_type,requested_at,requested_by,resident_id,review_notes,reviewed_at,reviewed_by,source,status
fin_selflog_undo|17 inrange[at]=17|at,by,done_at,id,invoice_id,line_id,line_pay,note,own_lines_fixed,paycheck_id,preview,resident_id,status,txn_ids,week
fin_session_payouts|4 inrange[created_at]=4|approved_at,approved_by,checkin_id,created_at,created_by,document_url,engine_recommendation,gross_amount,history,hours,id,in_kind_amount,ledger_txn_id,notes,paid_at,paid_by,program_cost,rate_per_hour,resident_ids,session_date,session_type,source,staff_id,status,void_reason
fin_settings|1 inrange[at]=1|at,key,on
fin_staff_expenses|7 inrange[created_at]=7|amount,approved_at,approved_by,category,created_at,created_by,denial_reason,description,engine_recommendation,expense_date,history,id,receipt_url,reimbursed_at,staff_id,status,void_reason
fin_statements|6 inrange[created_at]=6|created_at,filename,header,id,lines,locked,locked_at,locked_by,log,read_at,resolutions,splits,status,storage_path,uploaded_by,warnings
fin_transactions|5694 inrange[created_at]=5618|amount,balance_after,bucket,created_at,created_by,description,direction,engine_recommendation,excluded_from_balance,exclusion_reason,id,imported_at,legacy,legacy_bucket,legacy_import,legacy_kind,legacy_object_id,legacy_type,original_txn_id,reason,reference_id,reference_type,resident_id,type,void_of,voided
fin_vendor_checks|0|
fin_vendors|49 inrange[created_at]=49|active,address,bank_last4,bill_rate,contact_name,created_at,email,engine_recommendation,id,is_outside_employer,legacy,legacy_import,name,notes,pay_period_anchor,pay_period_frequency,pay_rate,payment_method,phone,tax_id,type,updated_at
financial_transactions|3489 inrange[at]=525|_migrated_at,_migrated_by,actual_case_management_paid,actual_rent_paid,allocations,amount,at,balance_after,bucket,deleted_at,deleted_by,deleted_reason,delta,gross_earnings,id,legacy_auto_split,net_remainder,notes,programmatic_contribution,reason,resident_id,snapshot,staff_email,staff_id,type,vendor_cash_cleared,vendor_cash_cleared_at,vendor_cash_cleared_by,vendor_cash_cleared_source
friction_audits|0|
ged_lessons|12 inrange[created_at]=12|content,created_at,id,model,order,subject,title
ged_progress|1 inrange[created_at]=1|created_at,launchpad,lessons,milestones,ready,resident_id,scores,updated_at
intake_flows|81 inrange[updated_at]=81|activity_at,answered_at,cancelled_at,completed_at,growth_note,id,kind,reminder_count,reminder_last_at,reminders,resident_id,resident_name,sent_at,sent_by_email,sent_by_id,sent_by_name,status,steps,title,updated_at
label_overrides|0|
layout_config|0|
ledger_entries|61 inrange[created_at]=61|account_id,amount_cents,category,created_at,created_by_id,created_by_name,currency,deleted_at,description,direction,due_date,id,is_recurring,linked_entity_id,linked_entity_type,parent_recurring_id,payee_name,recurring_active,recurring_frequency,recurring_last_scan_at,recurring_next_due_date,ref_number,resident_id,source_module,status,tenant_id,transaction_date,transaction_type,transfer_ref_id,updated_at,vendor_id
life_skills_progress|61 inrange[created_at]=61|_migrated_at,_migrated_by,chapter_id,completed_at,completed_by,created_at,group_session_verified_at,group_session_verified_by,id,phase_id,reflection_answers,resident_id,session_calendar_event_id,status,topics_checked,updated_at
login_attempts|6|count,email,last_attempt_at,locked_until
lp_pin_attempts|7|count,key,last_at,locked_until
lp_pin_reset_requests|2 inrange[created_at]=2|case_manager_id,closed_at,closed_by,created_at,id,phone_last4,resident_id,resident_name,status,texted
nex_activity|2 inrange[at]=2|actor,at,form_id,form_name,id,summary
nex_card_configs|10 inrange[updated_at]=4|cap_id,counter,counter_form,deleted_at,deleted_by,description,docs,forms,label,link_href,link_target,placed_at,placed_by,status,updated_at,updated_by,vertical_id
nex_card_layouts|0|
nex_forms|0|
nex_message_jobs|2 inrange[created_at]=2|channels,created_at,created_by,email_failed,email_sent,email_total,finished_at,id,people,skipped,sms_failed,sms_sent,sms_total,status
nex_os_schema|2 inrange[updated_at]=2|brand,capabilities_template,migrations,schema_version,updated_at,updated_by,version,verticals
nex_user_layouts|4 inrange[updated_at]=4|hidden,order,resident_actions_migrated_at,updated_at,user_id
nex_user_prefs|1 inrange[updated_at]=1|key,updated_at,user_id,value
overflow_transactions|149 inrange[timestamp]=149|_migrated_at,_migrated_by,actor_email,actor_id,amount_siphoned_to_overflow,delta_applied,edit,id,note,original_check_amount,paycheck_id,previous_overflow,primary_cap,resident_id,timestamp
par_assignments|9 inrange[created_at]=9|assigned_at,assigned_by,created_at,created_by,document_url,end_date,ended_at,ended_by,engine_recommendation,history,id,notes,partner_id,resident_id,status,void_reason
par_invite_tokens|7 inrange[created_at]=7|created_at,expires_at,id,partner_id,superseded,token_hash,used_at
par_login_attempts|1 inrange[updated_at]=1|count,identifier,locked_until,updated_at
par_memo_files|0|
par_memos|0|
par_partners|6 inrange[created_at]=6|created_at,created_by,document_url,email,engine_recommendation,first_name,history,id,invite_sent_at,last_login_at,last_name,linked_accounts,notes,organization,password_hash,phone,pin_hash,pin_updated_at,status,type,updated_at,void_reason,welcome_seen_at
par_permissions|14|granted,key,partner_id,set_at,set_by
par_questionnaires|5 inrange[created_at]=5|answers,created_at,created_by,id,partner_id,partner_name,status,updated_at
par_referrals|0|
par_sponsorships|0|
password_reset_tokens|0|
payment_transactions|1 inrange[created_at]=1|amount,brief_id,created_at,currency,payment_status,session_id,status
pillar_lessons|25 inrange[created_at]=25|audio,audio_voice,created_at,node_id,parts,pillar_id,title
pilot_requests|0|
platform_settings|1 inrange[at]=1|at,by,key,value
previews|4 inrange[created_at]=4|access_code,brief_id,business_name,client_name,created_at,id,notes,preview_url,slug,status,updated_at
program_timeline_reviews|67|_migrated_at,_migrated_by,checkpoint_key,id,notes,resident_id,reviewed_at,reviewed_by,via_session_id
re_campus_checkouts|1452 inrange[created_at]=1452|created_at,destination,distance_m,expected_return,geo_accuracy,geo_error,geofence_snapshot,geofence_status,id,lat,left_at,left_at_local,legacy,legacy_import,lng,note,overdue_minutes,resident_id,resident_name,returned_at,returned_at_local,returned_by_id,returned_by_name,returned_source,source
re_case_notes|4473 inrange[created_at]=4473|author,body,category,created_at,id,resident_id
re_check_ins|1423 inrange[created_at]=1423|created_at,data,id,notes,occurred_at,recorded_by,resident_id,status,type
re_checkin_answers|10|answers,checkin_id,id,recorded_by,resident_id,score,source,submitted_at
re_checkins|13 inrange[created_at]=13|answers,answers_score,area_notes,area_review,attended_sessions,checkin_date,completed_by,counted,created_at,employment_status,general_notes,history,hours_worked,house_rule_violations,id,in_kind_amount,income_this_week,mood_rating,not_counted_reason,payout_amount,payout_id,program_cost,program_fee_paid,resident_id,review_notes,reviewed_at,reviewed_by,savings_contribution,status,submitted_at,week_number
re_conduct_ledger|529 inrange[created_at]=529|created_at,document_id,history,id,incident_at,infraction_code,infraction_label,legacy,legacy_import,manual_page,manual_section,notes,points,recorded_by,resident_id,signature_status,signed_at,signer_name,tier_label,voided
re_documents|1171 inrange[created_at]=1171|archive_reason,archived,archived_at,archived_by,content_type,created_at,document_type,file_name,file_url,history,id,is_phi,kind,label,legacy_original,notes,pre_archive_status,relabeled_at,resident_id,size_bytes,source_type,status,storage_path,unarchived_at,unarchived_by,uploaded_at,uploaded_by
re_homework_tasks|1067 inrange[created_at]=1067|archive_note,archive_reason,archived,archived_at,archived_by,assigned_at,attachments,completed_at,created_at,description,due_at,due_days,history,id,legacy,legacy_import,pillar_assignment_id,pillar_id,program_week,reflection_notes,resident_id,staff_response,status,steps,submitted_at,title,updated_at,urgent,verified_at,verified_by
re_incidents|569 inrange[created_at]=569|action_taken,created_at,description,history,id,incident_date,incident_type,legacy,legacy_import,property_id,property_name,reported_by,resident_ids,resolution_notes,resolved_at,resolved_by,severity,sms_attempts,sms_sent,status,summary
re_intake|134 inrange[created_at]=134|answers,created_at,id,phi_rekeyed_at,resident_id,reviewed_at,reviewed_by,schema_version,status,submitted_at,submitted_by
re_life_skills_progress|61 inrange[created_at]=61|chapter_id,completed_at,completed_by,created_at,group_session_verified_at,group_session_verified_by,id,legacy,legacy_import,phase_id,pillar_id,reflection_answers,resident_id,status,topics_checked,updated_at
re_llm_budget|2 inrange[created_at]=1|cached_hits,created_at,fresh_calls,month,monthly_fresh_cap,total_requests,updated_at,updated_by
re_memos|16 inrange[created_at]=16|archive_reason,archived_at,archived_by,author,body,created_at,from_kind,id,last_reply_at,last_reply_by_kind,replies,resident_id,resident_seen_at,sms,staff_seen,status,subject,to_staff,tracked_from,vendor
re_mistake_clears|37 inrange[at]=37|at,by,expires_at,id,key,keys,override,reason,records,resident_id,restored_at
re_participant_state|32 inrange[updated_at]=32|completion_pct,enrollment_date,expected_week,pace_status,pillar_progress,program_day_current,resident_id,updated_at
re_phase_history|67 inrange[created_at]=67|changed_at,changed_by,created_at,from_phase,id,reason,resident_id,to_phase
re_pillar_assignments|711 inrange[created_at]=711|archive_note,archive_reason,archived,archived_at,archived_by,assigned_at,assigned_by,created_at,homework_task_id,id,legacy,legacy_import,node_snapshot,pillar_id,program_week,resident_id,resident_reason,scripture_reference,selected_option,staff_response,staff_response_at,staff_response_by,status,submitted_at,updated_at
re_pillars|4 inrange[created_at]=4|color_hex,created_at,icon_key,id,kicker,name,order,owner_role_default,subtitle,themes,updated_at
re_portal_staff_actions|63 inrange[at]=63|at,id,method,path,resident_id,staff,status_code
re_portal_tokens|387 inrange[created_at]=388|created_at,created_by,last_used_at,legacy_import,resident_id,revoked_at,revoked_by,token_hash
re_prompt_templates|1 inrange[created_at]=1|created_at,default_due_days,id,model,name,prompt_body,updated_at,version
re_properties|6 inrange[created_at]=6|address,city,created_at,history,house_manager,house_manager_id,id,name,notes,property_name,rooms,source,state,status,total_beds,zip
re_question_nodes|214|cache_key,educational_prompt,generated_at,generated_by,id,imported_at,options,pillar_id,profile_slice,program_week,question_text,queue_tier,source,status,template_id,usage_count
re_resident_reviews|7|answer_scores,counts,days,id,legacy,legacy_import,model,note,resident_id,resident_name,reviewed_at,reviewed_by,summary
re_residents|151 inrange[created_at]=151|archive_closed,archive_notes,archive_reason,archived_at,archived_by,baseline_completed_at,case_manager,created_at,created_by,current_phase,financial_review,financial_review_at,financial_review_by,first_name,funds_swept_at,ged_enabled,ged_enabled_at,ged_enabled_by,government_ids,history,housing,id,intake_date,intake_status,last_name,legacy_details,mobile_phone_enc,mobile_phone_hash,mobile_phone_last4,photo_storage_path,pillar_leads,pin_enc,pin_hash,pin_set_at,pin_set_by,preferred_name,previous_housing,previous_status,program_agreement_signed_at,program_agreement_source,roadmap,status,updated_at
re_review_jobs|7|days,finished_at,id,resident_id,result,started_at,started_by,status
re_room_assignments|43 inrange[created_at]=43|assigned_by,bed_id,created_at,history,id,move_in_date,move_out_date,move_out_reason,property_id,resident_id,room_id,room_label,status
re_room_ready|746 inrange[created_at]=746|created_at,date_et,demerit_batch_id,id,incident_id,legacy,legacy_import,missed,missed_at,property_id,resident_id,resident_name,result,result_at,result_by_id,result_by_name,result_note,room,tapped_at,tapped_at_local
re_settings|0|
re_touchpoint_sessions|370 inrange[created_at]=370|any_urgent,completed_at,conducted_by,created_at,id,legacy,legacy_import,notes,pillar_id,program_week,queue,resident_id,started_at
re_triage_assessments|0|
re_weekly_checkin_questions|4|kind,phase,questions,source,week
re_weekly_checkins|0|
re_welcome_video_events|13 inrange[at]=13|at,by,event,id,note,progress,resident_id
re_work_weeks|14|by_resident,days,resident_id,submitted_at,submitted_by,week_start
resident_activity_feed|193 inrange[at]=193|at,detail,id,kind,meta,resident_id
resident_calendar_events|342 inrange[created_at]=342|_migrated_at,_migrated_by,audience_user_ids,category,created_at,created_by,created_by_email,deleted_at,end_at,id,notes,resident_id,start_at,title,updated_at
resident_employment_demerits|7 inrange[created_at]=7|_migrated_at,_migrated_by,action,archived,case_notes,created_at,employer_name,id,issued_by_email,issued_by_id,issued_by_name,issued_by_role,job_title,points,reason_label,reason_slug,resident_id,resident_name,tier,tier_label
resident_employment_schedules|494 inrange[created_at]=494|_migrated_at,_migrated_by,closed_dates,created_at,employer_name,end_date,id,locked_out,locked_out_at,locked_out_reason,resident_id,start_date,updated_at,updated_by,updated_by_id,week_identifier,weekly_template
resident_financial_literacy|75 inrange[created_at]=75|allocations,balances,created_at,expenses,paychecks,resident_id,updated_at
resident_jobs|5 inrange[created_at]=5|created_at,created_by,deleted_at,employer_vendor_id,ended_at,hourly_rate,id,is_primary,notes,resident_id,started_at,status,title,updated_at,updated_by
resident_manual_redistributions|21 inrange[created_at]=21|cash_paid,created_at,created_by,id,iso_week,loan_apply,paycheck_count,reason,resident_id,savings_deposit,spec_snapshot,txn_ids,updated_at,updated_by,updated_by_id,week_end_iso,week_start_iso,weekly_gross
resident_memos|178 inrange[created_at]=178|archived_at,archived_by_email,archived_to_note_id,author_email,author_name,body,created_at,deleted_at,id,last_reply_at,last_reply_by_kind,last_reply_sa_notify_at,last_reply_sa_notify_status,replies,resident_id,sms_alert_status,status,subject
resident_milestones|874 inrange[created_at]=874|_migrated_at,_migrated_by,action_steps,archived_at,archived_reason,category_id,category_label,completed_at,completed_by,created_at,created_by,hurdle_id,hurdle_slug,id,milestone_title,order,phase_id,resident_id,status,success_criteria,survey_wiped_for_c2c_at
resident_note_acknowledgments|8539|acknowledged_at,id,note_at,note_author_name,note_author_user_id,note_id,resident_id,resident_name,session_type,user_email,user_id,user_role
resident_pdf_vault|946|_blob_sha,archived_at,archived_by,byte_size,document_title,document_type,executed_at,id,is_immutable,pdf_b64,pdf_storage_path,resident_id,sha256,signature_id,signer_legal_name,tamper_seal,template_slug,template_version_at_signing,vaulted_at,witness_email,witness_role,witness_user_id
resident_pillar_touchpoints|44 inrange[updated_at]=44|last_resolved_by_session_id,resident_id,state,updated_at,updated_by,updated_by_id
resident_portal_tokens|105 inrange[created_at]=105|access_count,created_at,created_by_email,created_by_id,id,last_accessed_at,resident_id,revoke_reason,revoked_at,revoked_by,token
resident_reviews|3|counts,days,id,note,resident_id,resident_name,reviewed_at,reviewed_by_email,reviewed_by_id,reviewed_by_name,summary
resident_schedule_confirmations|1763 inrange[created_at]=1763|confirmed_at,confirmed_ip,confirmed_user_agent,created_at,created_by_email,dispatch_status,dispatched_sms_audit_id,entity_id,entity_kind,escalation_fired_at,id,kind,label,resident_id,resident_name,resident_phone,scheduler_email,scheduler_user_id,sent_at,shift_end_at,shift_start_at,status,token,updated_at
resident_spending_log|13 inrange[at]=13|amount,at,category,id,notes,resident_id,staff_email,staff_id,week_label
resident_weekly_column_overrides|234|column,deleted_at,deleted_by,deleted_by_id,id,iso_week,locked_at,locked_by_email,locked_by_id,locked_by_name,previous_value,reason,resident_id,value,voided_reason
residents|128 inrange[created_at]=128|_blob_sha,_migrated_at,_migrated_by,adopted_signature,archive_notes,archive_reason,archived_at,archived_by,archived_by_email,assigned_case_manager_assigned_at,assigned_case_manager_assigned_by,assigned_case_manager_id,bed_id,big_four,big_four_birth_certificate,big_four_dd214,big_four_social_security_card,big_four_state_id,c2c_baseline_flagged_at,c2c_baseline_required,c2c_fresh_start_at,c2c_reminder_count,c2c_reminder_last_by,c2c_reminder_last_sent_at,certifications,clinical_assessment_completed_at,clinical_assessment_completed_by,clinical_assessment_notes,clinical_assessment_status,created_at,
roi_burn_entries|0|
roi_config|1 inrange[updated_at]=1|credit_price_per_raw,markup,unit_cost,updated_at
roi_projects|0|
room_ready_checkins|768 inrange[created_at]=768|created_at,date_et,demerit_batch_id,id,incident_id,missed,missed_at,property_id,resident_id,resident_name,result,result_at,result_by_id,result_by_name,result_note,room,tapped_at,tapped_at_local
sa_ops_notes|1 inrange[created_at]=1|body,created_at,id,owner_email,pinned,title,updated_at
sanctuary_incidents|597 inrange[created_at]=597|archived_at,archived_by,archived_by_email,archived_to_note_id,category,co_resident_ids,created_at,created_by,created_by_email,created_by_role,description,group_size,history,id,incident_group_id,occurred_at,property_address,property_id,resident_id,resident_name,resolution_notes,resolution_notes_updated_at,resolution_notes_updated_by,resolved_at,resolved_by,resolved_by_email,severity,status,summary
sandbox_activity|38 inrange[at]=38|at,id,meta,session_id,subject,verb
sandbox_records|201 inrange[created_at]=201|created_at,data,id,kind,session_id
sandbox_sessions|33 inrange[created_at]=33|created_at,expires_at,id,industry,kpis,presenter_hosted,updated_at
savings_withdrawal_requests|22|amount,amount_cents,decided_at,decided_by,decided_by_email,denial_reason,id,reason,requested_at,requested_by,requested_by_display_name,requested_by_email,requested_by_role,resident_id,resident_name,status,withdrawal_txn_id
sch_audit_log|495 inrange[at]=495|action,actor,after,at,before,event_id,event_title,id,note,series_id
sch_events|338 inrange[created_at]=338|assigned_resident_ids,assigned_staff_ids,cancel_reason,category,completed_at,completed_by,conflicts,created_at,created_by,current_enrollment,end_time,event_type,has_conflicts,id,is_mandatory,legacy,legacy_import,location,max_capacity,notes,occurrence_index,partner_bookings,partner_id,public_count,recurring,self_booked_resident_ids,series_id,shared_program,start_time,status,title,updated_at,visibility
sch_public_bookings|0|
sch_tasks|0|
showcase_narration|81 inrange[at]=0|at,base,key,text
showcase_public|1|data,day,key,segments,voice
showcase_settings|1 inrange[at]=0|at,by,key,voice
site_baa_requests|0|
site_content|18|key,seeded_at,source,value
site_donations|0|
site_inquiries|1 inrange[created_at]=1|created_at,email,id,inquiry_type,message,name,organization,role,status
site_intake_submissions|2 inrange[created_at]=2|created_at,data,email,id,status
site_labor_leads|0|
site_life_intakes|0|
site_life_partnership_leads|0|
site_media|1|gallery,slots
site_newsletter|1 inrange[created_at]=1|created_at,email,id,status
site_sms_optins|0|
sms_dispatch_audit|58 inrange[at]=58|actor_email,at,category,error,id,message_length,message_preview,provider,provider_message_id,raw_body_length,recipient_kind,recipient_name,recipient_phone,recipient_user_id,related_entity,sender_label,status
sms_message_logs|44 inrange[at]=44|actor_email,at,category,direction,error,id,message_length,message_preview,provider,provider_message_id,provider_state,recipient_name,recipient_phone,related_entity,status,trigger
sms_recipients|0|
sms_rules|0|
sms_settings|445 inrange[at]=445|at,key
spiritual_week_checkins|2|answers,any_urgent,counselor_name,counselor_role,counselor_user_id,deleted_at,id,phase,program_week,questions_snapshot,resident_id,resident_name,submitted_at,urgent_alerts
status_checks|1 inrange[timestamp]=1|client_name,id,timestamp
sts_homework_tasks|1074 inrange[created_at]=1074|assigned_at,attachments,completed_at,created_at,deleted_at,deleted_by,deleted_by_id,deleted_reason,description,due_at,due_days,flag_reason,flagged_at,flagged_by,id,node_id,option_id,pillar_id,program_week,reflection_notes,resident_id,staff_notes,status,steps,submitted_at,title,updated_at,urgent,verified_at,verified_by
sts_participant_state|64 inrange[created_at]=64|active_flags,actual_completion_pct,completed_node_ids,created_at,enrollment_date,expected_completion_pct,expected_week,id,last_touchpoint_at,pace_status,pillar_progress,program_day_current,resident_id,unlocked_node_ids,updated_at,variance_ratio
sts_pillar_assignments|649 inrange[created_at]=649|assigned_at,assigned_by,assigned_by_name,assigned_by_role,cascaded_from_homework,created_at,deleted_at,deleted_by,deleted_by_id,deleted_reason,homework_task_id,id,node_snapshot,pillar_id,program_week,resident_delivery,resident_id,resident_name,resident_reason,selected_option_id,selected_option_letter,staff_responded_at,staff_response,staff_response_before_scrub,staff_response_by,staff_response_by_name,staff_response_provenance,staff_response_scrubbed_at,status,submitted_at,updated_at
sts_touchpoint_sessions|370 inrange[created_at]=370|any_urgent,auto_alerts_sent,completed_at,conducted_by,conducted_by_name,conducted_by_role,created_at,deleted_at,id,notes_free_text,pillar_id,program_week,queue,resident_id,resident_name,started_at
submissions|1 inrange[created_at]=1|address,created_at,email,message,name,phone,service,submission_id,timeline,type
sys_audit|2 inrange[at]=2|action,at,by,from,id,to
sys_console_audit|224 inrange[at]=224|action,actor,at,changes,id,target_id,target_kind,target_label
sys_data_sync_meta|5 inrange[at]=5|at,id,key
sys_data_sync_runs|6|by,collections,dup_skipped,error,finished_at,id,inserted,live_url,mode,removed,skipped,skips,started_at,status,updated
sys_deletion_log|69 inrange[at]=69|at,by,count,items,kind,linked,linked_transactions,row,via
sys_fix_explanations|7 inrange[at]=7|at,code,key,steps,title,user_id
sys_fix_questions|7 inrange[at]=7|answer,at,code,question,session_id,step,user_id
sys_glitch_reports|0|
sys_migration_exceptions|18686|collection,doc_id,logged_at,reason,run_id,type
sys_migration_log|6965 inrange[timestamp]=6965|blob_offloads,collection,integrity_notes,records_read,records_written,run_id,skipped_count,source,target_collection,timestamp,unmatched_count
sys_migrations|13 inrange[at]=8|assignments,at,by,deleted,finished_at,homework,id,imported,key,marked_received,ncn,penalties,posted,removed,residents,result,rows,started_at,status
sys_problem_obsolete|3|cleared_at,cleared_by,code,history,key,problem_id,reason,snapshot,status
sys_roles|1 inrange[created_at]=1|audience,cards,created_at,created_by,description,id,permissions,title,updated_at
sys_snapshot_imports|1|by,counts,heartbeat,progress,stamp,status
ua_check_ins|5|housemate_notes,id,property_id,property_name,reviewed_at,reviewed_by,room_cleanliness,room_id,staff_override,status,submitted_at,ua_resident_id,ua_resident_name,week_identifier,weekly_observations
users|12 inrange[created_at]=12|card_access,card_access_updated,created_at,created_by,email,id,linked_accounts,mobile_phone_number,must_change_password,name,partner_id,password_hash,password_updated_at,picture,pin_hash,pin_source,pin_updated_at,previous_email,profile_updated_at,role,sms_alerts_enabled,staff_permission_log,staff_permissions,status,title,visible_cards
vocational_placements|83 inrange[created_at]=83|auto_seeded,created_at,created_by_email,created_by_id,deleted_at,deleted_by_email,end_date,id,notes,placement_partner,resident_id,resident_name,start_date,status,updated_at,updated_by_email,updated_by_id,vocational_track
