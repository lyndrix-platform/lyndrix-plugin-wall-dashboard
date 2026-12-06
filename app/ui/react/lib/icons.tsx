// The icon set: a fixed subset of lucide, bundled (tree-shaken) so the tablet
// loads no icon font. Configuration files name icons the Material Symbols way
// (`weekend`, `bathtub`) like the rest of Lyndrix; this table maps those names.
// An unknown name draws a neutral dot instead of failing.
import React from 'react'
import {
  AlarmClock, Armchair, Baby, Bath, Bed, BedDouble, Blinds, Bot, BrushCleaning, CalendarDays, Car, Check,
  ChevronDown, ChevronUp, Circle, CircleAlert, Clapperboard, Cloud, CloudFog, CloudLightning, CloudRain,
  CloudSnow, CloudSun, CookingPot, DoorClosed, DoorOpen, Droplets, Fan, Fence, Flower2, Footprints, Gamepad2, Grid2x2,
  Hammer,
  House, Info, Lamp, LampCeiling, LampFloor, Laptop, Lightbulb, ListChecks, LoaderCircle, Lock, Maximize, Mic, MicOff,
  Minimize, Monitor, Moon, MoonStar, Pause, Play, Plug, Power, Radar, Server, Settings, Shield, ShieldAlert,
  ShieldCheck, ShowerHead, SkipBack, SkipForward, SlidersHorizontal, Sofa, Speaker, Square, Sun, Sunset, Thermometer, Timer, Trash2,
  TreePine, Tv, Utensils, Warehouse, WashingMachine, WifiOff, Wind, Wrench, X, Zap,
  Bell, CircleCheck, Cpu, Flame, HardDrive, LayoutGrid, LogOut, Minus, Music, Plus, QrCode, Share2, Sparkles,
  TriangleAlert, Users, Volume2, Wifi, Workflow,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

const ICONS: Record<string, LucideIcon> = {
  // rooms
  home: House, house: House, weekend: Sofa, chair: Armchair, table_restaurant: Utensils, restaurant: Utensils,
  countertops: CookingPot, kitchen: CookingPot, door_front: DoorClosed, meeting_room: DoorClosed,
  door_open: DoorOpen, bed: BedDouble, king_bed: Bed, crib: Baby, child_care: Baby, bathtub: Bath,
  shower: ShowerHead, construction: Wrench, handyman: Hammer, local_laundry_service: WashingMachine,
  deck: Flower2, balcony: Flower2, fence: Fence, window: Grid2x2, yard: TreePine, garage: Warehouse, directions_car: Car, dns: Server,
  // lights and devices
  tune: SlidersHorizontal, lightbulb: Lightbulb, light: LampCeiling, floor_lamp: LampFloor, table_lamp: Lamp, tv: Tv,
  sports_esports: Gamepad2, computer: Monitor, laptop: Laptop, power: Power, outlet: Plug, mode_fan: Fan,
  speaker: Speaker, blinds: Blinds, roller_shades: Blinds, vacuum: BrushCleaning,
  // modes and scenes
  light_mode: Sun, wb_twilight: Sunset, bedtime: Moon, nights_stay: MoonStar, movie: Clapperboard,
  // values
  alarm: AlarmClock, delete: Trash2, info: Info, thermostat: Thermometer, water_drop: Droplets,
  directions_walk: Footprints, sensors: Radar, bolt: Zap, calendar_month: CalendarDays, timer: Timer,
  checklist: ListChecks, smart_toy: Bot, shield: Shield, lock: Lock,
  // controls
  expand_less: ChevronUp, expand_more: ChevronDown, stop: Square, close: X, play_arrow: Play, pause: Pause,
  skip_previous: SkipBack, skip_next: SkipForward, check: Check, error: CircleAlert, wifi_off: WifiOff,
  progress: LoaderCircle, fullscreen: Maximize, fullscreen_exit: Minimize, mic: Mic, mic_off: MicOff, settings: Settings,
  verified_user: ShieldCheck, gpp_maybe: ShieldAlert, circle: Circle,
  remove: Minus, add: Plus, logout: LogOut, apps: LayoutGrid, groups: Users, check_circle: CircleCheck,
  warning: TriangleAlert, notifications: Bell,
  // house status, media, guests, admin
  local_fire_department: Flame, auto_mode: Sparkles, music_note: Music, volume_up: Volume2, qr_code: QrCode,
  wifi: Wifi, share: Share2, memory: Cpu, storage: HardDrive, account_tree: Workflow, folder: HardDrive,
  // weather
  cloud: Cloud, partly_cloudy: CloudSun, rainy: CloudRain, snowy: CloudSnow, foggy: CloudFog,
  thunderstorm: CloudLightning, air: Wind,
}

export function Icon({ name, size = 22, className }: { name: string; size?: number; className?: string }) {
  const Glyph = ICONS[name] ?? Circle
  return <Glyph size={size} strokeWidth={1.9} className={className} aria-hidden="true" focusable="false" />
}

/** Home Assistant weather condition → icon name. */
export function weatherIcon(condition: string | undefined): string {
  switch (condition) {
    case 'sunny': return 'light_mode'
    case 'clear-night': return 'nights_stay'
    case 'partlycloudy': return 'partly_cloudy'
    case 'rainy': case 'pouring': case 'hail': case 'snowy-rainy': return 'rainy'
    case 'snowy': return 'snowy'
    case 'fog': return 'foggy'
    case 'lightning': case 'lightning-rainy': return 'thunderstorm'
    case 'windy': case 'windy-variant': return 'air'
    default: return 'cloud'
  }
}
