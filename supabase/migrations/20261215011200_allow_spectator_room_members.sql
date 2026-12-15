ALTER TABLE public.room_members DROP CONSTRAINT IF EXISTS room_members_member_role_check;
ALTER TABLE public.room_members ADD CONSTRAINT room_members_member_role_check CHECK (member_role IN ('owner', 'member', 'spectator'));
