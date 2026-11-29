CREATE INDEX ix_workorder_park_status_updated ON work_order(campus_id,status,updated_at,id);
CREATE INDEX ix_workitem_order_device ON work_order_device_item(work_order_id,device_id);
