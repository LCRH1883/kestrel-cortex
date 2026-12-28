import {
  ArrowDown, ArrowDownToLine, ArrowDownWideNarrow, ArrowLeft, ArrowLeftRight, ArrowRight, ArrowUp, ArrowUpDown,
  ArrowUpNarrowWide, ArrowUpToLine, Ban, Bell, Bold, BookOpen, BookOpenText, Bot, Calendar, CalendarClock,
  ChartColumn, Check, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, ChevronsUpDown, CircleAlert, CircleCheck,
  CircleHelp, CircleMinus, CirclePlay, CircleX, ClipboardList, Clock, CloudDownload, CloudUpload, Code, Copy,
  CornerDownLeft, Crosshair, Database, Download, Ellipsis, Eraser, ExternalLink, Eye, EyeOff, File, FileArchive,
  FileCheck, FileDiff, FilePlus, FileSearch, FileText, FileType, Flag, Folder, FolderOpen, FolderPlus, GitBranch,
  GitFork, GripVertical, HardDrive, Hash, Highlighter, History, House, IdCard, Image, Import, Inbox, Info, Italic,
  Key, Landmark, Languages, Lightbulb, Link, List, ListFilter, ListOrdered, LoaderCircle, Lock, LockOpen, LogIn,
  LogOut, Mail, MapPin, Maximize, Maximize2, Menu, Merge, MessageCircle, MessageSquare, MessageSquareText, Minus,
  Monitor, MoveHorizontal, MoveVertical, Network, PanelLeft, PanelLeftClose, PanelLeftOpen, PanelRight, Paperclip,
  Pause, PenLine, Pencil, Phone, PictureInPicture2, Pin, Play, Plus, Printer, Redo2, RefreshCw, RotateCcw, RotateCw, Rows3, Save,
  Scale, ScanText, Scissors, Search, Send, Settings, Share2, ShieldCheck, SlidersHorizontal, Smartphone, Sparkles,
  Square, SquareArrowOutUpRight, SquareCheck, SquarePen, SquarePlus, Star, Stethoscope, Table, Tag, Trash2,
  TrendingUp, TriangleAlert, Type, Underline, Undo2, Unlink, Upload, User, UserPlus, Users, Volume2, VolumeX, Waypoints,
  Workflow, X, Zap, ZoomIn, ZoomOut,
  Strikethrough, type LucideIcon,
} from "lucide-react";
import type { CSSProperties, HTMLAttributes } from "react";

/**
 * Every icon in the app, from one set (Lucide, ISC licence), at one size and line weight. Screens import from here,
 * never from an icon package.
 *
 * An icon is decoration and hidden from screen readers unless it is given an `aria-label`. It scales with the text
 * around it (`fontSize`), like the `.anticon` class the styles use.
 */
export type IconProps = HTMLAttributes<HTMLSpanElement> & { spin?: boolean; rotate?: number; style?: CSSProperties };

function icon(Shape: LucideIcon, filled = false) {
  return function Icon({ spin, rotate, className, ...rest }: IconProps) {
    const named = !!rest["aria-label"];
    return (
      <span role={named ? "img" : undefined} aria-hidden={named ? undefined : true} {...rest}
        className={`anticon${className ? ` ${className}` : ""}`}>
        <Shape size="1.15em" strokeWidth={1.75} fill={filled ? "currentColor" : "none"} focusable={false} aria-hidden
          className={spin ? "icon-spin" : undefined} style={rotate ? { transform: `rotate(${rotate}deg)` } : undefined} />
      </span>
    );
  };
}

export const PlusOutlined = icon(Plus);
export const DeleteOutlined = icon(Trash2);
export const EditOutlined = icon(Pencil);
export const FileTextOutlined = icon(FileText);
export const CloseOutlined = icon(X);
export const ExportOutlined = icon(ExternalLink);
export const CheckOutlined = icon(Check);
export const LinkOutlined = icon(Link);
export const CopyOutlined = icon(Copy);
export const DownloadOutlined = icon(Download);
export const DownOutlined = icon(ChevronDown);
export const SearchOutlined = icon(Search);
export const FilePdfOutlined = icon(FileText);
export const ArrowLeftOutlined = icon(ArrowLeft);
export const UploadOutlined = icon(Upload);
export const PaperClipOutlined = icon(Paperclip);
export const FileSearchOutlined = icon(FileSearch);
export const EyeOutlined = icon(Eye);
export const StrikethroughOutlined = icon(Strikethrough);
export const ExclamationCircleOutlined = icon(CircleAlert);
export const CalendarOutlined = icon(Calendar);
export const WarningOutlined = icon(TriangleAlert);
export const SaveOutlined = icon(Save);
export const RobotOutlined = icon(Bot);
export const PushpinOutlined = icon(Pin);
export const EllipsisOutlined = icon(Ellipsis);
export const ArrowUpOutlined = icon(ArrowUp);
export const WarningFilled = icon(TriangleAlert);
export const StopOutlined = icon(Ban);
export const ReloadOutlined = icon(RotateCw);
export const ArrowDownOutlined = icon(ArrowDown);
export const SwapOutlined = icon(ArrowLeftRight);
export const SendOutlined = icon(Send);
export const NodeIndexOutlined = icon(Waypoints);
export const LockOutlined = icon(Lock);
export const ColumnWidthOutlined = icon(MoveHorizontal);
export const CheckCircleFilled = icon(CircleCheck);
export const UndoOutlined = icon(Undo2);
export const SoundOutlined = icon(Volume2);
export const ScissorOutlined = icon(Scissors);
export const RightOutlined = icon(ChevronRight);
export const LeftOutlined = icon(ChevronLeft);
export const InboxOutlined = icon(Inbox);
export const FieldTimeOutlined = icon(Clock);
export const CheckSquareOutlined = icon(SquareCheck);
export const CheckCircleOutlined = icon(CircleCheck);
export const TeamOutlined = icon(Users);
export const MessageOutlined = icon(MessageSquare);
export const InfoCircleOutlined = icon(Info);
export const FormOutlined = icon(SquarePen);
export const FolderOpenOutlined = icon(FolderOpen);
export const CloudDownloadOutlined = icon(CloudDownload);
export const BookOutlined = icon(BookOpen);
export const AimOutlined = icon(Crosshair);
export const ZoomOutOutlined = icon(ZoomOut);
export const ZoomInOutlined = icon(ZoomIn);
export const VerticalAlignTopOutlined = icon(ArrowUpToLine);
export const VerticalAlignBottomOutlined = icon(ArrowDownToLine);
export const UpOutlined = icon(ChevronUp);
export const TagOutlined = icon(Tag);
export const SyncOutlined = icon(RefreshCw);
export const SortDescendingOutlined = icon(ArrowDownWideNarrow);
export const SortAscendingOutlined = icon(ArrowUpNarrowWide);
export const ShareAltOutlined = icon(Share2);
export const SettingOutlined = icon(Settings);
export const QuestionCircleOutlined = icon(CircleHelp);
export const PrinterOutlined = icon(Printer);
export const NodeExpandOutlined = icon(Network);
export const MinusCircleOutlined = icon(CircleMinus);
export const LoadingOutlined = icon(LoaderCircle);
export const FolderOutlined = icon(Folder);
export const FlagOutlined = icon(Flag);
export const FilterOutlined = icon(ListFilter);
export const FileWordOutlined = icon(FileType);
export const FileDoneOutlined = icon(FileCheck);
export const FileAddOutlined = icon(FilePlus);
export const EyeInvisibleOutlined = icon(EyeOff);
export const ClockCircleOutlined = icon(Clock);
export const CaretRightOutlined = icon(Play);
export const BranchesOutlined = icon(GitBranch);
export const ArrowRightOutlined = icon(ArrowRight);
export const ApartmentOutlined = icon(Network);
export const BarsOutlined = icon(Menu);
export const BorderOutlined = icon(Square);
export const CaretDownOutlined = icon(ChevronDown);
export const CodeOutlined = icon(Code);
export const CommentOutlined = icon(MessageSquareText);
export const EnterOutlined = icon(CornerDownLeft);
export const ExclamationOutlined = icon(CircleAlert);
export const ExpandAltOutlined = icon(Maximize2);
export const ExpandOutlined = icon(Maximize);
export const FileOutlined = icon(File);
export const FlagFilled = icon(Flag, true);
export const FolderAddOutlined = icon(FolderPlus);
export const ForkOutlined = icon(GitFork);
export const HolderOutlined = icon(GripVertical);
export const KeyOutlined = icon(Key);
export const MailOutlined = icon(Mail);
export const MenuFoldOutlined = icon(PanelLeftClose);
export const MenuUnfoldOutlined = icon(PanelLeftOpen);
export const MinusOutlined = icon(Minus);
export const OrderedListOutlined = icon(ListOrdered);
export const PartitionOutlined = icon(Workflow);
export const PlusSquareOutlined = icon(SquarePlus);
export const PushpinFilled = icon(Pin, true);
export const RedoOutlined = icon(Redo2);
export const RollbackOutlined = icon(Undo2);
export const ScanOutlined = icon(ScanText);
export const SelectOutlined = icon(SquareArrowOutUpRight);
export const StarFilled = icon(Star, true);
export const StarOutlined = icon(Star);
export const UnorderedListOutlined = icon(List);
export const UserAddOutlined = icon(UserPlus);
export const HomeOutlined = icon(House);
export const AuditOutlined = icon(FileSearch);
export const BarChartOutlined = icon(ChartColumn);
export const BellOutlined = icon(Bell);
export const BoldOutlined = icon(Bold);
export const BulbOutlined = icon(Lightbulb);
export const ClearOutlined = icon(Eraser);
export const CloseCircleFilled = icon(CircleX);
export const CloudUploadOutlined = icon(CloudUpload);
export const ColumnHeightOutlined = icon(MoveVertical);
export const DatabaseOutlined = icon(Database);
export const DesktopOutlined = icon(Monitor);
export const DiffOutlined = icon(FileDiff);
export const DisconnectOutlined = icon(Unlink);
export const EnvironmentOutlined = icon(MapPin);
export const ExclamationCircleFilled = icon(CircleAlert);
export const FileZipOutlined = icon(FileArchive);
export const FontSizeOutlined = icon(Type);
export const HddOutlined = icon(HardDrive);
export const HighlightOutlined = icon(Highlighter);
export const HistoryOutlined = icon(History);
export const IdcardOutlined = icon(IdCard);
export const ImportOutlined = icon(Import);
export const ItalicOutlined = icon(Italic);
export const LoginOutlined = icon(LogIn);
export const LogoutOutlined = icon(LogOut);
export const MedicineBoxOutlined = icon(Stethoscope);
export const MergeCellsOutlined = icon(Merge);
export const MobileOutlined = icon(Smartphone);
export const NumberOutlined = icon(Hash);
export const PhoneOutlined = icon(Phone);
export const PictureOutlined = icon(Image);
export const PlayCircleOutlined = icon(CirclePlay);
export const PauseOutlined = icon(Pause);
export const RewindOutlined = icon(RotateCcw);
export const MutedOutlined = icon(VolumeX);
export const ReadOutlined = icon(BookOpenText);
export const RiseOutlined = icon(TrendingUp);
export const SafetyCertificateOutlined = icon(ShieldCheck);
export const ScheduleOutlined = icon(CalendarClock);
export const SnippetsOutlined = icon(ClipboardList);
export const TableOutlined = icon(Table);
export const ThunderboltOutlined = icon(Zap);
export const TranslationOutlined = icon(Languages);
export const UnderlineOutlined = icon(Underline);
export const UnlockOutlined = icon(LockOpen);
export const UserOutlined = icon(User);
export const WhatsAppOutlined = icon(MessageCircle);

// Places and controls of the shell.
export const OverviewIcon = icon(House);
export const ClaimsIcon = icon(Scale);
export const CourtIcon = icon(Landmark);
export const WriteIcon = icon(PenLine);
export const PanelRightIcon = icon(PanelRight);
export const PanelLeftIcon = icon(PanelLeft);
export const AiIcon = icon(Sparkles);
export const PopOutIcon = icon(PictureInPicture2);
export const SwitchIcon = icon(ChevronsUpDown);
export const DisplayIcon = icon(SlidersHorizontal);
export const ErrorIcon = icon(CircleX);
export const SortIcon = icon(ArrowUpDown);
export const TableIcon = icon(Rows3);
